from __future__ import annotations

import math
import os
import struct
import uuid
import wave
import zipfile
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

from backend import auth, db, parsers


def _create_sample_wav(path: Path, duration_sec: float, notes_hz: list[float]) -> None:
    """Create a gentle practice cadence WAV file (no external audio tools needed)."""
    sample_rate = 22050
    num_samples = int(sample_rate * duration_sec)
    segment_len = max(1, num_samples // len(notes_hz))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            seg_idx = min(i // segment_len, len(notes_hz) - 1)
            local_t = (i % segment_len) / sample_rate
            seg_dur = segment_len / sample_rate
            freq = notes_hz[seg_idx]

            # Smooth bell-like envelope with gentle pauses between phrases
            if local_t > seg_dur * 0.78:
                amp = 0.0
            else:
                attack = min(1.0, local_t / 0.04)
                decay = math.exp(-2.8 * local_t)
                amp = 0.28 * attack * decay

            val = amp * (
                math.sin(2.0 * math.pi * freq * t)
                + 0.25 * math.sin(2.0 * math.pi * (freq * 2.0) * t)
            )
            sample = max(-32767, min(32767, int(val * 32767)))
            frames.extend(struct.pack("<h", sample))

        wf.writeframes(bytes(frames))


def _create_unit1_pdf(path: Path) -> None:
    doc = fitz.open()
    page1 = doc.new_page(width=595, height=842)
    text_p1 = (
        "UNIT 1: DAILY ROUTINES & PRESENT SIMPLE\n"
        "Level: A1-A2  |  Topic: Everyday Communication\n"
        "------------------------------------------------------------\n\n"
        "1. Key Vocabulary\n"
        "- wake up /weik up/: thuc day (start the day)\n"
        "- brush my teeth: danh rang\n"
        "- commute to work: di lam hang ngay\n"
        "- take a short break: nghi giai lao ngan\n"
        "- unwind in the evening: thu gian vao buoi toi\n\n"
        "2. Grammar Focus: Present Simple\n"
        "We use the Present Simple for habits, routines, and general facts.\n"
        "- I / You / We / They + V (base form)\n"
        "  Example: I wake up at 6:30 AM every weekday.\n"
        "- He / She / It + V-s / V-es\n"
        "  Example: She usually reads a book before bed.\n\n"
        "3. Frequency Adverbs\n"
        "always (100%) > usually (80%) > often (60%) > sometimes (40%) > rarely (15%) > never (0%)\n"
        "Tip: Place frequency adverbs BEFORE the main verb, but AFTER 'to be'.\n"
        "  Example: He is always on time for class.\n"
    )
    page1.insert_textbox(fitz.Rect(50, 52, 545, 790), text_p1, fontsize=12, fontname="helv")

    page2 = doc.new_page(width=595, height=842)
    text_p2 = (
        "4. Reading Dialogue: A Morning Chat\n"
        "------------------------------------------------------------\n\n"
        "Anna: Hi Ben! You look energetic today. What time do you usually wake up?\n\n"
        "Ben: Hey Anna! I usually wake up at six thirty. I drink a glass of warm water,\n"
        "     then I go for a quick jog in the park.\n\n"
        "Anna: That sounds great! Do you cook breakfast at home?\n\n"
        "Ben: Yes, I always make oatmeal or eggs. It gives me energy for the whole morning.\n"
        "     What about you?\n\n"
        "Anna: I sometimes sleep in until seven fifteen, so I just grab a coffee and a sandwich\n"
        "      on my way to the office.\n\n"
        "5. Practice Questions\n"
        "- What time do you wake up on weekdays?\n"
        "- What do you usually do to unwind after school or work?\n"
        "- Read the dialogue aloud three times at a steady pace.\n"
    )
    page2.insert_textbox(fitz.Rect(50, 52, 545, 790), text_p2, fontsize=12, fontname="helv")
    doc.save(str(path))
    doc.close()


def _create_unit2_docx(path: Path) -> None:
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:rPr><w:b/></w:rPr><w:t>Unit 2: Ordering Food at a Café</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:i/></w:rPr><w:t>Level: B1-B2 | Topic: Polite Expressions &amp; Real-life Listening</w:t></w:r>
    </w:p>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading2"/></w:pPr>
      <w:r><w:rPr><w:b/></w:rPr><w:t>1. Useful Phrases</w:t></w:r>
    </w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Expression</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Meaning &amp; Usage</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Could I get an iced latte, please?</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Cách gọi đồ uống lịch sự, tự nhiên hơn "I want".</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Is that for here or to go?</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Bạn dùng tại quán hay mang đi?</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>I'd like light ice and less sugar.</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Tùy chỉnh lượng đá và đường khi gọi món.</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Keep the change.</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Không cần thối lại tiền thừa.</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading2"/></w:pPr>
      <w:r><w:rPr><w:b/></w:rPr><w:t>2. Sample Dialogue</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:b/></w:rPr><w:t>Barista: </w:t></w:r>
      <w:r><w:t>Good afternoon! What can I get started for you today?</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:b/></w:rPr><w:t>Customer: </w:t></w:r>
      <w:r><w:t>Hi there. Could I have a medium iced latte with oat milk, please? Oh, and less sugar.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:b/></w:rPr><w:t>Barista: </w:t></w:r>
      <w:r><w:t>Sure thing! Would you like anything to eat with that? Our almond croissants just came out of the oven.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:b/></w:rPr><w:t>Customer: </w:t></w:r>
      <w:r><w:t>Sounds delicious, I'll take one croissant as well. For here, please.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:b/></w:rPr><w:t>Barista: </w:t></w:r>
      <w:r><w:t>That comes to $8.50. You can tap your card right here whenever you're ready.</w:t></w:r>
    </w:p>
  </w:body>
</w:document>"""

    with zipfile.ZipFile(str(path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


def _create_unit1_guide_txt(path: Path) -> None:
    content = """# Hướng dẫn luyện đọc — Unit 1: Daily Routines

## 1. Trọng tâm phát âm & IPA
- routine /ruːˈtiːn/ — nhấn âm hai, kéo dài âm /iː/
- usually /ˈjuː.ʒu.ə.li/ — chú ý âm /ʒ/ đọc mềm như "gi" nhẹ
- energetic /ˌen.əˈdʒet.ɪk/ — nhấn âm ba (/ˈdʒet/)
- oatmeal /ˈəʊt.miːl/ — đọc nối rõ nguyên âm đôi /əʊ/
- sandwich /ˈsæn.wɪtʃ/ — âm "d" thường được lược bỏ khi đọc nhanh

## 2. Mẹo nối âm từng câu (Shadowing)
- "wake up at six thirty" -> nối âm: wake-up-at (/weɪk ʌp æt/)
- "go for a quick jog" -> đọc lướt "for a" thành /fərə/
- "What about you?" -> nối nhẹ "What-about" và lên giọng cuối câu hỏi

## 3. Lộ trình luyện đọc 3 bước
- Bước 1: Bật tốc độ 0.75x, nghe hết bài để nắm ngữ điệu.
- Bước 2: Dùng nút Đặt điểm A / Đặt điểm B để lặp lại từng đoạn ngắn 3–5 lần.
- Bước 3: Tăng lên 1x rồi 1.25x, đọc đuổi theo (shadowing) và đánh dấu hoàn thành!
"""
    path.write_text(content, encoding="utf-8")


def _insert_file_record(
    conn,
    kind: str,
    original_name: str,
    stored_name: str,
    mime_type: str,
    file_path: Path,
) -> int:
    extracted_text = ""
    extracted_html = ""
    if kind in {"lecture", "guide"}:
        extracted_text, extracted_html = parsers.extract_document_content(
            file_path, Path(original_name).suffix
        )
    cur = conn.execute(
        """
        INSERT INTO files
            (kind, original_name, stored_name, mime_type, size_bytes, extracted_text, extracted_html, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            kind,
            original_name,
            stored_name,
            mime_type,
            file_path.stat().st_size,
            extracted_text,
            extracted_html,
            auth.iso_utc(),
        ),
    )
    return int(cur.lastrowid)


def ensure_env_admin() -> None:
    """Create a teacher account from ADMIN_EMAIL / ADMIN_PASSWORD env vars if set."""
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    name = os.environ.get("ADMIN_NAME", "Giáo viên").strip() or "Giáo viên"
    if not email or len(password) < 6:
        return

    conn = db.get_db()
    try:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing:
            return
        conn.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, email, auth.hash_password(password), "teacher", auth.iso_utc()),
        )
        conn.commit()
    finally:
        conn.close()


def seed_demo_data() -> None:
    conn = db.get_db()
    try:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count > 0:
            return

        now = auth.iso_utc()
        cur_teacher = conn.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                "Cô Minh Anh",
                "teacher@linguaread.vn",
                auth.hash_password("teacher123"),
                "teacher",
                now,
            ),
        )
        teacher_id = int(cur_teacher.lastrowid)

        conn.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                "Nguyễn Gia Bảo",
                "student@linguaread.vn",
                auth.hash_password("student123"),
                "student",
                now,
            ),
        )

        # --- Unit 1: PDF + WAV + TXT guide ---
        u1_pdf_name = f"{uuid.uuid4().hex}.pdf"
        u1_pdf_path = db.get_file_path("lecture", u1_pdf_name)
        _create_unit1_pdf(u1_pdf_path)
        u1_pdf_id = _insert_file_record(
            conn,
            "lecture",
            "Unit 1 - Daily Routines.pdf",
            u1_pdf_name,
            parsers.get_mime_type(".pdf", "lecture"),
            u1_pdf_path,
        )

        u1_wav_name = f"{uuid.uuid4().hex}.wav"
        u1_wav_path = db.get_file_path("audio", u1_wav_name)
        _create_sample_wav(
            u1_wav_path,
            12.0,
            [261.63, 293.66, 329.63, 392.00, 329.63, 293.66, 349.23, 392.00],
        )
        u1_wav_id = _insert_file_record(
            conn,
            "audio",
            "Unit 1 - Audio mau (nhịp luyện đọc).wav",
            u1_wav_name,
            parsers.get_mime_type(".wav", "audio"),
            u1_wav_path,
        )

        u1_guide_name = f"{uuid.uuid4().hex}.txt"
        u1_guide_path = db.get_file_path("guide", u1_guide_name)
        _create_unit1_guide_txt(u1_guide_path)
        u1_guide_id = _insert_file_record(
            conn,
            "guide",
            "Hướng dẫn đọc - Unit 1.txt",
            u1_guide_name,
            parsers.get_mime_type(".txt", "guide"),
            u1_guide_path,
        )

        conn.execute(
            """
            INSERT INTO lessons
                (teacher_id, title, description, topic, level, reading_notes,
                 lecture_file_id, audio_file_id, guide_file_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                teacher_id,
                "Unit 1: Daily Routines & Present Simple",
                "Luyện từ vựng thói quen hằng ngày, cấu trúc thì Hiện tại đơn và hội thoại buổi sáng. "
                "(Lưu ý: file âm thanh đính kèm là âm nhịp mẫu 12 giây — giáo viên có thể tải MP3/WAV thu âm thật để thay thế.)",
                "Giao tiếp",
                "Lớp 1",
                "Đọc chậm từng câu trong hội thoại giữa Anna và Ben.\n"
                "Chú ý nhấn trọng âm vào các từ chỉ tần suất: usually, always, sometimes.\n"
                "Luyện lặp lại cặp câu hỏi - trả lời với tốc độ 0.75x trước khi tăng lên 1x.",
                u1_pdf_id,
                u1_wav_id,
                u1_guide_id,
                now,
                now,
            ),
        )

        # --- Unit 2: DOCX + WAV + inline reading notes ---
        u2_docx_name = f"{uuid.uuid4().hex}.docx"
        u2_docx_path = db.get_file_path("lecture", u2_docx_name)
        _create_unit2_docx(u2_docx_path)
        u2_docx_id = _insert_file_record(
            conn,
            "lecture",
            "Unit 2 - Ordering Food at a Cafe.docx",
            u2_docx_name,
            parsers.get_mime_type(".docx", "lecture"),
            u2_docx_path,
        )

        u2_wav_name = f"{uuid.uuid4().hex}.wav"
        u2_wav_path = db.get_file_path("audio", u2_wav_name)
        _create_sample_wav(
            u2_wav_path,
            10.0,
            [293.66, 329.63, 392.00, 440.00, 392.00, 329.63],
        )
        u2_wav_id = _insert_file_record(
            conn,
            "audio",
            "Unit 2 - Audio mau (Cafe dialogue).wav",
            u2_wav_name,
            parsers.get_mime_type(".wav", "audio"),
            u2_wav_path,
        )

        conn.execute(
            """
            INSERT INTO lessons
                (teacher_id, title, description, topic, level, reading_notes,
                 lecture_file_id, audio_file_id, guide_file_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                teacher_id,
                "Unit 2: Ordering Food at a Café",
                "Thực hành cách gọi đồ uống lịch sự, tùy chỉnh món và thanh toán tại quán cà phê bằng file bài giảng Word (.docx). "
                "(Âm thanh mẫu 10 giây giúp thử tính năng tốc độ và lặp đoạn A-B.)",
                "Giao tiếp",
                "Lớp 3",
                "1. IPA trọng tâm:\n"
                "- croissant /ˈkwɑː.sɑːnt/ (Anh-Mỹ) hoặc /ˈkrwæs.ɒ̃/\n"
                "- oat milk /əʊt mɪlk/\n"
                "- almond /ˈɑː.mənd/ (âm 'l' câm)\n\n"
                "2. Nối âm & ngữ điệu:\n"
                "- 'Could I have a...' -> nối mềm /kʊdaɪ hæv ə/\n"
                "- 'for here or to go?' -> lên giọng ở 'here', xuống giọng ở 'go'.\n"
                "- Thử dùng nút Đọc mẫu tiếng Anh (TTS) ngay bên dưới để nghe từng câu!",
                u2_docx_id,
                u2_wav_id,
                None,
                now,
                now,
            ),
        )

        conn.commit()
    finally:
        conn.close()
