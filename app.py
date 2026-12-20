import json
import os
import sqlite3
from datetime import datetime
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from openai import OpenAI

# ---------------------------------------------------------------- 페이지 기본 설정
st.set_page_config(
    page_title="名刺交換 첫 만남의 일본어",
    page_icon="💼",
    layout="wide",
)

# ---------------------------------------------------------------- 비밀 설정 (OpenAI API 키 & 관리자 비밀번호)
def get_secret(key: str, default: str = "") -> str:
    try:
        return st.secrets.get(key, os.environ.get(key, default))
    except Exception:
        return os.environ.get(key, default)

OPENAI_API_KEY = get_secret("OPENAI_API_KEY")
ADMIN_PASSWORD = get_secret("ADMIN_PASSWORD", "0987")
MODEL = get_secret("MEISHI_MODEL", "gpt-4o")  # 비용 절감과 속도에 유리한 기본값
LEVEL = "日本語を学ぶ韓国の専門大学2年生(卒業年次)、中級"

# ---------------------------------------------------------------- DB 초기화 (학생 기록 저장)
DB_PATH = "meishi_logs.db"

def init_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            student_id TEXT,
            student_name TEXT,
            scenario TEXT,
            student_text TEXT,
            ai_reply TEXT,
            ai_reply_ko TEXT,
            is_good INTEGER,
            better_expr TEXT,
            feedback_ko TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mail_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            student_id TEXT,
            student_name TEXT,
            original_mail TEXT,
            good_ko TEXT,
            points_ko TEXT,
            corrected_mail TEXT,
            meaning_ko TEXT
        )
    """)
    conn.commit()
    return conn

conn = init_db()

def save_chat_log(student_id, student_name, scenario, student_text, ai_res):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO chat_logs (
            timestamp, student_id, student_name, scenario,
            student_text, ai_reply, ai_reply_ko, is_good, better_expr, feedback_ko
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        now, student_id, student_name, scenario, student_text,
        ai_res.get("reply", ""),
        ai_res.get("reply_ko", ""),
        1 if ai_res.get("good") else 0,
        ai_res.get("better", ""),
        ai_res.get("note_ko", "")
    ))
    conn.commit()

def save_mail_log(student_id, student_name, original_mail, ai_res):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    points_str = "\n".join(ai_res.get("points_ko", []))
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO mail_logs (
            timestamp, student_id, student_name, original_mail,
            good_ko, points_ko, corrected_mail, meaning_ko
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        now, student_id, student_name, original_mail,
        ai_res.get("good_ko", ""),
        points_str,
        ai_res.get("corrected", ""),
        ai_res.get("meaning_ko", "")
    ))
    conn.commit()

# ---------------------------------------------------------------- 브라우저 일본어 음성(TTS) 버튼 컴포넌트
# ---------------------------------------------------------------- OpenAI 자연스러운 일본어 음성(TTS)
@st.cache_data(show_spinner=False)
def generate_openai_tts(text: str, voice: str = "onyx") -> bytes:
    """OpenAI TTS로 자연스러운 일본어 음성(MP3)을 생성합니다. 같은 문장은 캐시됩니다."""
    client = OpenAI(api_key=OPENAI_API_KEY)
    clean_text = str(text).replace("李", "イ")
    resp = client.audio.speech.create(
        model="tts-1",   # 더 고음질이 필요하면 "tts-1-hd" 또는 "gpt-4o-mini-tts"
        voice=voice,     # 남성: "onyx", "echo" / 여성: "nova", "shimmer", "alloy"
        input=clean_text,
    )
    return resp.content

def render_tts_button(text: str, label: str = "🔊 듣기", auto_play: bool = False):
    # OpenAI API 키가 있으면 자연스러운 AI 음성 사용
    if OPENAI_API_KEY:
        btn_key = f"tts_{abs(hash(text + label))}"
        if auto_play:
            try:
                audio_bytes = generate_openai_tts(text)
                st.audio(audio_bytes, format="audio/mp3", autoplay=True)
            except Exception:
                pass
        else:
            if st.button(label, key=btn_key):
                try:
                    audio_bytes = generate_openai_tts(text)
                    st.audio(audio_bytes, format="audio/mp3", autoplay=True)
                except Exception as e:
                    st.error(f"음성 생성 오류: {e}")
        return

    # API 키가 없을 때만 기존 브라우저 기본 음성으로 동작
    safe_text = json.dumps(str(text).replace("李", "イ"), ensure_ascii=False)
    auto_js = "speakNow();" if auto_play else ""
    html_code = f"""
    <div style="margin:2px 0;">
      <button onclick="speakNow()" style="
        background:#f0f2f6; border:1px solid #d0d3d9; border-radius:8px;
        padding:4px 12px; font-size:13px; cursor:pointer; color:#1c2233;
      ">{label}</button>
    </div>
    <script>
      function speakNow() {{
        try {{
          const u = new SpeechSynthesisUtterance({safe_text});
          u.lang = "ja-JP";
          u.rate = 0.9;
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(u);
        }} catch(e) {{}}
      }}
      {auto_js}
    </script>
    """
    components.html(html_code, height=38)

# ---------------------------------------------------------------- 브라우저 마이크 음성 인식(STT) 도우미
def render_voice_input_helper():
    html_code = """
    <div style="display:flex; align-items:center; gap:10px; font-family:sans-serif; padding:4px 0;">
      <button id="micBtn" onclick="toggleMic()" style="
        background:#1f2f5c; color:#fff; border:none; border-radius:8px;
        padding:8px 16px; font-size:14px; font-weight:700; cursor:pointer;
      ">🎤 말하기 (일본어)</button>
      <span id="statusTxt" style="font-size:13px; color:#5b6275;">버튼을 누르고 일본어로 말한 뒤, 아래 텍스트를 복사해 입력란에 붙여넣으세요.</span>
    </div>
    <div style="display:flex; gap:8px; margin-top:6px;">
      <input id="resultBox" readonly placeholder="음성 인식 결과가 여기에 표시됩니다..." style="
        flex:1; padding:8px 10px; border:1px solid #ccc; border-radius:6px; font-size:15px;
      "/>
      <button onclick="copyResult()" style="
        background:#d9442b; color:#fff; border:none; border-radius:6px;
        padding:8px 14px; font-size:13px; font-weight:600; cursor:pointer;
      ">복사</button>
    </div>
    <script>
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      let rec = null, listening = false;
      const btn = document.getElementById("micBtn");
      const statusTxt = document.getElementById("statusTxt");
      const resultBox = document.getElementById("resultBox");

      if (!SR) {
        btn.disabled = true;
        btn.style.background = "#999";
        statusTxt.textContent = "이 브라우저는 음성 인식을 지원하지 않습니다. 크롬이나 엣지를 사용해 주세요.";
      }

      function toggleMic() {
        if (!SR) return;
        if (listening) {
          rec.stop();
          return;
        }
        rec = new SR();
        rec.lang = "ja-JP";
        rec.interimResults = true;
        rec.continuous = false;
        let finalTranscript = "";
        rec.onstart = () => {
          listening = true;
          btn.textContent = "⏹️ 듣는 중 (누르면 중지)";
          btn.style.background = "#d9442b";
          statusTxt.textContent = "일본어로 말씀해 주세요...";
        };
        rec.onresult = (e) => {
          let interim = "";
          for (let i = e.resultIndex; i < e.results.length; i++) {
            const t = e.results[i][0].transcript;
            if (e.results[i].isFinal) finalTranscript += t;
            else interim += t;
          }
          resultBox.value = finalTranscript + interim;
        };
        rec.onerror = (e) => {
          statusTxt.textContent = "마이크 오류(" + e.error + "). 브라우저 마이크 권한을 확인해 주세요.";
        };
        rec.onend = () => {
          listening = false;
          btn.textContent = "🎤 말하기 (일본어)";
          btn.style.background = "#1f2f5c";
          if (resultBox.value) {
            statusTxt.textContent = "인식 완료! '복사' 버튼을 눌러 아래 입력란에 붙여넣어 전송하세요.";
          }
        };
        rec.start();
      }

      function copyResult() {
        if (!resultBox.value) return;
        navigator.clipboard.writeText(resultBox.value).then(() => {
          statusTxt.textContent = "복사되었습니다! 아래 입력란에 붙여넣기(Ctrl+V) 후 전송하세요.";
        });
      }
    </script>
    """
    components.html(html_code, height=96)

# ---------------------------------------------------------------- 시나리오 및 기본 데이터
SCENARIOS = [
    {
        "title": "1. 기본 교환",
        "who": "田中健一",
        "sit": "さくら商事 응접실. 田中 과장을 처음 만났습니다. 먼저 자기소개를 하며 명함을 건네세요.",
        "extra": "",
        "open": None,
        "hints": [
            "はじめまして。韓国貿易の李サンミンと申します。どうぞよろしくお願いいたします。",
            "頂戴いたします。本日はお忙しい中、お時間をいただきありがとうございます。"
        ],
        "fallback": [
            ("ご丁寧にありがとうございます。さくら商事の田中と申します。こちらこそ、よろしくお願いいたします。", "정중하게 감사합니다. 사쿠라상사의 다나카라고 합니다. 저야말로 잘 부탁드립니다."),
            ("いえいえ、遠いところをお越しいただき、ありがとうございます。どうぞおかけください。", "아닙니다, 먼 곳까지 와 주셔서 감사합니다. 앉으시지요.")
        ]
    },
    {
        "title": "2. 이름 읽기 확인",
        "who": "東海林誠",
        "sit": "상대가 먼저 명함을 건넸습니다. 명함에는 「東海林 誠」라고 적혀 있는데 읽는 법을 모르겠습니다. 명함을 받고, 읽는 법을 정중히 물어보세요.",
        "extra": "あなたの名字「東海林」は「しょうじ」と読む。",
        "open": ("本日はお越しいただきありがとうございます。私の名刺でございます。", "오늘 와 주셔서 감사합니다. 제 명함입니다."),
        "hints": [
            "頂戴いたします。失礼ですが、お名前は何とお読みすればよろしいでしょうか。",
            "東海林様でいらっしゃいますね。韓国貿易の李と申します。どうぞよろしくお願いいたします。"
        ],
        "fallback": [
            ("「しょうじ」と読みます。珍しい名字ですので、よく聞かれるんですよ。", "'쇼지'라고 읽습니다. 드문 성이라 자주 질문을 받습니다."),
            ("こちらこそ、どうぞよろしくお願いいたします。", "저야말로 잘 부탁드립니다.")
        ]
    },
    {
        "title": "3. 명함이 떨어졌을 때",
        "who": "田中健一",
        "sit": "田中 과장이 명함을 건넸는데, 하필 내 명함이 다 떨어졌습니다. 명함을 받고, 사정을 말하며 사과하세요.",
        "extra": "",
        "open": ("はじめまして。さくら商事の田中と申します。よろしくお願いいたします。", "처음 뵙겠습니다. 사쿠라상사의 다나카라고 합니다. 잘 부탁드립니다."),
        "hints": [
            "頂戴いたします。韓国貿易の李と申します。申し訳ございません、あいにく名刺を切らしておりまして。",
            "後日、改めてお送りいたします。どうぞよろしくお願いいたします。"
        ],
        "fallback": [
            ("いえいえ、どうぞお気になさらないでください。", "아닙니다, 신경 쓰지 마십시오."),
            ("ありがとうございます。こちらこそ、よろしくお願いいたします。", "감사합니다. 저야말로 잘 부탁드립니다.")
        ]
    }
]

MAIL_TEMPLATE = """件名:本日のお礼(韓国貿易 李)

田中様

本日はお忙しい中、お時間を(    )、誠にありがとうございました。
田中様に(    )ことができ、大変うれしく存じます。
今後ともどうぞよろしくお願い(    )。

韓国貿易 李サンミン"""

MAIL_MODEL = """件名:本日のお礼(韓国貿易 李)

田中様

本日はお忙しい中、お時間をいただき、誠にありがとうございました。
田中様にお目にかかることができ、大変うれしく存じます。
今後ともどうぞよろしくお願い申し上げます。

韓国貿易 李サンミン"""

# ---------------------------------------------------------------- OpenAI API 호출 함수
def ask_openai_json(system_prompt: str, user_text: str) -> dict:
    client = OpenAI(api_key=OPENAI_API_KEY)
    resp = client.chat.completions.create(
        model=MODEL,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=0.3,
    )
    raw = resp.choices[0].message.content.strip()
    return json.loads(raw)

def rule_based_feedback(t: str) -> dict:
    if "もらい" in t or "もらう" in t:
        return {"good": False, "better": "頂戴いたします。", "note_ko": "もらう 대신 겸양어 頂戴する・いただく를 씁니다."}
    if "です" in t and ("李" in t or "イ" in t) and "申し" not in t:
        return {"good": False, "better": "韓国貿易の李と申します。", "note_ko": "이름을 말할 때는 言う의 겸양어 申す를 써서 ～と申します라고 합니다."}
    if "お願いします" in t:
        return {"good": False, "better": "どうぞよろしくお願いいたします。", "note_ko": "첫 대면에서는 する의 겸양어 いたす를 써서 お願いいたします가 더 정중합니다."}
    if "すみません" in t:
        return {"good": False, "better": "申し訳ございません。", "note_ko": "비즈니스에서 사과할 때는 申し訳ございません이 알맞습니다."}
    return {"good": True, "better": "", "note_ko": "상황에 맞는 정중한 표현입니다."}

# ---------------------------------------------------------------- 사이드바: 학생 정보 & 관리자 로그인
with st.sidebar:
    st.markdown("### 🎓 학생 정보 입력")
    student_id = st.text_input("학번", placeholder="예: 20261234", key="sid")
    student_name = st.text_input("이름", placeholder="예: 홍길동", key="sname")
    if OPENAI_API_KEY:
        st.success(f"🟢 AI 대화·첨삭 모드 ({MODEL})")
    else:
        st.warning("🟡 기본 연습 모드 (API 키 미설정)")

    st.divider()
    st.markdown("### 🔒 교수님(관리자) 모드")
    admin_pw_input = st.text_input("관리자 비밀번호", type="password", key="admin_pw")
    is_admin = (admin_pw_input == ADMIN_PASSWORD)

# ---------------------------------------------------------------- 관리자 대시보드 화면
if is_admin:
    st.title("🔐 관리자 페이지 — 학생 학습 기록")
    st.caption("학생들이 제출한 AI 대화 기록과 감사 메일 첨삭 결과를 확인하고 다운로드할 수 있습니다.")

    tab_a, tab_b = st.tabs(["💬 대화 연습 기록", "✉️ 감사 메일 제출 기록"])

    with tab_a:
        df_chat = pd.read_sql_query("SELECT * FROM chat_logs ORDER BY id DESC", conn)
        st.metric("총 대화 발화 수", len(df_chat))
        if not df_chat.empty:
            st.dataframe(df_chat, use_container_width=True)
            csv_chat = df_chat.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "📥 대화 기록 엑셀(CSV) 다운로드",
                data=csv_chat,
                file_name=f"meishi_chat_logs_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv"
            )
        else:
            st.info("아직 저장된 대화 기록이 없습니다.")

    with tab_b:
        df_mail = pd.read_sql_query("SELECT * FROM mail_logs ORDER BY id DESC", conn)
        st.metric("총 메일 제출 수", len(df_mail))
        if not df_mail.empty:
            st.dataframe(df_mail, use_container_width=True)
            csv_mail = df_mail.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "📥 메일 기록 엑셀(CSV) 다운로드",
                data=csv_mail,
                file_name=f"meishi_mail_logs_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv"
            )
        else:
            st.info("아직 저장된 메일 제출 기록이 없습니다.")

    st.stop()

# ---------------------------------------------------------------- 학생용 메인 화면
st.markdown("**서일대학교** | 비즈니스일본어과 · 실용일본어")
st.title("名刺交換 첫 만남의 일본어")
st.write("한국무역 신입사원 이상민이 도쿄의 さくら商事를 처음 방문합니다. 명함을 건네는 그 30초를 보고, 이해하고, 말하고, 써 봅니다.")

tab1, tab2, tab3, tab4 = st.tabs(["1 문화", "2 표현", "3 대화 연습", "4 작문 (お礼メール)"])

# ---- 탭 1: 문화
with tab1:
    st.subheader("壱 한국과 일본, 어디가 다를까")
    st.caption("두 나라 모두 공손하게 두 손을 씁니다. 차이는 세부 절차에 있습니다.")
    cmp_df = pd.DataFrame([
        ["건네는 방식", "악수와 함께, 한 손으로 건네고 다른 손으로 받침", "名刺入れ(명함지갑) 위에 올려 두 손으로, 상대가 읽을 수 있는 방향으로 (상대보다 낮은 위치로)"],
        ["순서", "비교적 자유로움", "방문한 쪽, 아랫사람이 먼저 (테이블 너머가 아니라 서서 마주 보고)"],
        ["받은 뒤", "확인하고 바로 지갑에 넣는 일이 많음", "면담 내내 테이블 위에 둠 (여러 명이면 앉은 순서대로 나란히)"]
    ], columns=["구분", "한국", "일본"])
    st.table(cmp_df)

# ---- 탭 2: 표현 (듣기 버튼 포함)
with tab2:
    st.subheader("弐 자신을 낮추는 세 가지 표현")
    st.caption("명함을 상대보다 낮게 내밀듯이, 말에서도 자기 쪽을 낮춥니다. 듣기 버튼을 눌러 소리로 확인해 보세요.")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.info("~~私は李です。~~\n\n### 李と申します。\n言う → 申す. 자기 이름을 말할 때 자신을 낮춥니다.")
        render_tts_button("李と申します。")
    with c2:
        st.info("~~よろしくお願いします。~~\n\n### よろしくお願いいたします。\nする → いたす. 첫 대면에서는 한 단계 더 정중하게.")
        render_tts_button("よろしくお願いいたします。")
    with c3:
        st.info("~~名刺をもらいます。~~\n\n### 頂戴いたします。\nもらう → いただく・頂戴する. 받는 행위를 낮춥니다.")
        render_tts_button("頂戴いたします。")

# ---- 탭 3: 대화 연습 (음성 말하기 + 자동 듣기 포함)
with tab3:
    st.subheader("参 대화 연습")
    if not student_id or not student_name:
        st.warning("👈 왼쪽 사이드바에 **학번과 이름**을 먼저 입력해 주세요. 입력해야 학습 기록이 교수님께 제출됩니다.")

    sc_titles = [s["title"] for s in SCENARIOS]
    selected_title = st.radio("상황 선택", sc_titles, horizontal=True)
    sc_idx = sc_titles.index(selected_title)
    sc = SCENARIOS[sc_idx]

    st.markdown(f"**상황:** {sc['sit']}")

    state_key = f"chat_history_{sc_idx}"
    if state_key not in st.session_state:
        st.session_state[state_key] = []
        if sc["open"]:
            st.session_state[state_key].append({
                "me": False,
                "t": sc["open"][0],
                "ko": sc["open"][1]
            })

    # 대화 내역 표시 (상대방 말풍선마다 듣기 버튼 제공)
    msgs = st.session_state[state_key]
    for idx, m in enumerate(msgs):
        role = "user" if m["me"] else "assistant"
        with st.chat_message(role):
            who_label = "李 (나)" if m["me"] else f"{sc['who']} 課長"
            st.markdown(f"**{who_label}:** {m['t']}")
            if m.get("ko"):
                st.caption(m["ko"])
            if not m["me"]:
                is_latest = (idx == len(msgs) - 1) and st.session_state.pop("autoplay_last", False)
                render_tts_button(m["t"], label="🔊 듣기", auto_play=is_latest)
            if m.get("fb"):
                fb = m["fb"]
                if fb.get("good"):
                    st.success(f"✅ 좋습니다: {fb.get('note_ko', '')}")
                else:
                    st.error(f"💡 이렇게 말하면 더 좋습니다: **{fb.get('better', '')}**\n\n{fb.get('note_ko', '')}")

    # 마이크 음성 입력 도우미
    with st.expander("🎤 마이크로 일본어 말하기 (크롬/엣지 권장)", expanded=True):
        render_voice_input_helper()

    col_h, col_r = st.columns([1, 1])
    with col_h:
        if st.button("💡 힌트 보기"):
            turn = sum(1 for m in st.session_state[state_key] if m["me"])
            st.info(sc["hints"][min(turn, len(sc["hints"]) - 1)])
    with col_r:
        if st.button("🔄 처음부터"):
            del st.session_state[state_key]
            st.rerun()

    user_msg = st.chat_input("일본어로 입력하거나 위 마이크에서 복사한 문장을 붙여넣으세요...")
    if user_msg:
        sid = student_id.strip() or "미입력"
        sname = student_name.strip() or "미입력"
        turn = sum(1 for m in st.session_state[state_key] if m["me"])

        me_entry = {"me": True, "t": user_msg}
        st.session_state[state_key].append(me_entry)

        ai_res = None
        if OPENAI_API_KEY:
            lines = []
            for m in st.session_state[state_key][-12:]:
                lines.append(("李" if m["me"] else sc["who"]) + ": " + m["t"])
            system_prompt = (
                f"あなたは日本語授業のロールプレイ相手です。役は「さくら商事 営業部 課長 {sc['who']}」。"
                f"相手は初めて訪問してきた韓国貿易の新入社員、李サンミン({LEVEL})。{sc['extra']}\n"
                "最後の李の発話を評価し、課長として返答する。\n"
                "必ず次のキーを持つJSONオブジェクトのみを返すこと:\n"
                f"- reply: {sc['who']}としての自然な返答。日本語、2文以内、丁寧なビジネス敬語。\n"
                "- reply_ko: reply의 자연스러운 한국어 번역.\n"
                "- good: 李の最後の発話がこの場面にふさわしい謙譲表現と丁寧さならtrue、そうでなければfalse。\n"
                "- better: より適切な言い方(日本語1〜2文)。goodがtrueなら空文字。\n"
                "- note_ko: 한국어 1~2문장 피드백. 어떤 겸양표현을 왜 쓰는지 구체적으로. 좋은 점이 있으면 먼저 짚기."
            )
            user_text = f"場面(韓国語): {sc['sit']}\nこれまでの会話:\n" + "\n".join(lines)
            try:
                ai_res = ask_openai_json(system_prompt, user_text)
            except Exception as e:
                st.warning(f"AI 호출에 실패해 기본 연습 모드로 답합니다. ({e})")

        if not ai_res:
            fb = rule_based_feedback(user_msg)
            rep_jp, rep_ko = sc["fallback"][min(turn, len(sc["fallback"]) - 1)]
            ai_res = {
                "reply": rep_jp,
                "reply_ko": rep_ko,
                "good": fb["good"],
                "better": fb["better"],
                "note_ko": fb["note_ko"]
            }

        me_entry["fb"] = {
            "good": ai_res.get("good", True),
            "better": ai_res.get("better", ""),
            "note_ko": ai_res.get("note_ko", "")
        }
        st.session_state[state_key].append({
            "me": False,
            "t": ai_res.get("reply", ""),
            "ko": ai_res.get("reply_ko", "")
        })
        st.session_state["autoplay_last"] = True

        # DB 저장 (관리자 확인용)
        save_chat_log(sid, sname, sc["title"], user_msg, ai_res)
        st.rerun()

# ---- 탭 4: 작문 (감사 메일)
with tab4:
    st.subheader("四 お礼メール 쓰기")
    st.caption("방문한 날 저녁, 田中 과장에게 감사 메일을 보냅니다. 괄호 안을 채워 세 문장을 완성해 보세요.")

    col_left, col_right = st.columns(2)
    with col_left:
        mail_input = st.text_area("감사 메일 작성", value=MAIL_TEMPLATE, height=260)
        b1, b2 = st.columns(2)
        check_btn = b1.button("✅ 첨삭 받기 및 제출", type="primary")
        model_btn = b2.button("📖 모범문 보기")

    with col_right:
        if model_btn:
            st.markdown("### 모범문")
            st.code(MAIL_MODEL, language="text")
            st.markdown("- **いただき**: もらう의 겸양어\n- **お目にかかる**: 会う의 겸양어\n- **申し上げます**: 言う의 겸양어")

        if check_btn:
            sid = student_id.strip() or "미입력"
            sname = student_name.strip() or "미입력"
            if not OPENAI_API_KEY:
                st.warning("현재 기본 연습 모드입니다. 아래 모범문과 비교해 보세요.")
                st.code(MAIL_MODEL, language="text")
                save_mail_log(sid, sname, mail_input, {
                    "good_ko": "기본 모드 제출",
                    "points_ko": [],
                    "corrected": MAIL_MODEL,
                    "meaning_ko": ""
                })
            else:
                with st.spinner("AI가 메일을 첨삭하고 있습니다..."):
                    system_prompt = (
                        f"{LEVEL}が、取引先を初めて訪問して名刺交換をした日に送るお礼メールを書いた。添削する。\n"
                        "corrected 以外の値はすべて韓国語(한국어)で書く。日本語の表現を引用するときだけ日本語を使う。\n"
                        "必ず次のキーを持つJSONオブジェクトのみを返すこと:\n"
                        "- good_ko: 잘한 점 한 문장.\n"
                        "- points_ko: '학생이 쓴 표현 → 고친 표현: 왜 고쳤는지' 형식의 한국어 한 문장씩 2~4개의 배열.\n"
                        "- corrected: 添削後のメール全文(日本語。件名・宛名・署名を含む。)\n"
                        "- meaning_ko: 고친 메일의 뜻을 자연스러운 한국어로 옮긴 글."
                    )
                    try:
                        mail_res = ask_openai_json(system_prompt, "学生のメール:\n" + mail_input)
                        save_mail_log(sid, sname, mail_input, mail_res)

                        st.markdown("### 첨삭 결과 (제출 완료)")
                        st.markdown(f"**잘한 점:** {mail_res.get('good_ko', '')}")
                        st.markdown("**고친 곳과 이유:**")
                        for p in mail_res.get("points_ko", []):
                            st.markdown(f"- {p}")
                        st.markdown("**고친 메일:**")
                        st.code(mail_res.get("corrected", ""), language="text")
                        st.markdown(f"**우리말 뜻:**\n{mail_res.get('meaning_ko', '')}")
                    except Exception as e:
                        st.error(f"첨삭 중 오류가 발생했습니다: {e}")
