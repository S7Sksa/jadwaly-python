# شرح الملف: الاتصال بخدمة Gemini واستخراج المحاضرات والإجابة عن الأسئلة.
"""طبقة Gemini: قراءة الجدول من PDF/صورة، وأسئلة الشات. كل شيء اختياري ويعمل بدونه."""
import json
import os
import sys
import time
import random

from core import analyze_schedule, normalize_extracted

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MAX_PAGES = 5
MAX_PIXELS = 20_000_000
MIN_INK_RATIO = 0.001

EXTRACT_PROMPT = (
    "اقرأ صورة جدول جامعي واستخرج بيانات صفوف المقررات فقط. أعد JSON صالحًا على شكل مصفوفة، "
    "من دون Markdown أو شرح. لكل صف أعد المفاتيح التالية دائمًا: "
    "code (رمز المقرر)، subject (اسم المقرر كما يظهر)، kind (نوع الشعبة مثل نظري أو عملي أو عن بُعد أو مشروع)، "
    "إذا كان نوع الشعبة أونلاين أو افتراضيًا أو عن بعد، أعد kind بالقيمة «عن بُعد». "
    "credit_hours (الساعات المعتمدة إذا كانت ظاهرة كرقم)، days (رموز الأيام كما تظهر في خانة الأيام)، "
    "time (وقت بداية ونهاية الشعبة كما يظهر)، room (القاعة)، doctor (اسم المحاضر). "
    "لا تخمّن قيمة غير مقروءة: استخدم نصًا فارغًا للحقل الناقص، ولا تضع قيمة افتراضية للساعات. "
    "أعد أيضًا uncertain_fields كمصفوفة من أسماء الحقول غير الواضحة حرفيًا من هذه القائمة فقط: "
    "subject, days, time, room, doctor, code. إذا كانت الخانة واضحة اجعل المصفوفة فارغة. "
    "في جدول EduGate المقصود، رموز الأيام أرقام منفصلة من 1 إلى 5 داخل خانة التاريخ والوقت والقاعة، "
    "وقد يظهر أكثر من يوم للصف مثل 3 1. أعد هذه الرموز في days كما هي، ولا تعتمد ترتيبها. "
    "المطابقة ثابتة: 1 الأحد، 2 الاثنين، 3 الثلاثاء، 4 الأربعاء، 5 الخميس. "
    "لا تخلط رمز اليوم مع رقم الشعبة مثل 3231، أو رمز القاعة مثل 1-4-2-17، أو تاريخ التسجيل. "
    "إذا كُتبت أسماء الأيام بدل الأرقام فحوّلها إلى الرمز المقابل من 1 إلى 5. "
    "اقرأ الأرقام العربية والهندية، واحتفظ بعلامتي ص/م عند ظهورهما في الوقت. "
    "أعد time كنطاق كامل ببداية ثم نهاية بصيغة HH:MM ص/م - HH:MM ص/م، "
    "ولا تترك الوقت في حقل منفصل للبداية والنهاية. في صف مثل CEN 1252 اقرأ days=3 1، "
    "والوقت 02:30 م - 03:45 م، والقاعة 1-4-2-17. "
    "إذا امتد الجدول على صفحات أو صور متعددة، اجمع الصفوف كلها ولا تكرر الصف نفسه. "
    "ليكن uncertain_fields موجودًا في كل صف: استخدم [] عند وضوح كل القيم، أو أسماء الحقول التي تحتاج تحققًا. "
    "مثال شكل العنصر: {\"code\":\"CSC 101\",\"subject\":\"اسم المادة\",\"kind\":\"نظري\","
    "\"credit_hours\":\"3\",\"days\":\"1 3\",\"time\":\"08:00 ص - 09:15 ص\","
    "\"room\":\"A12\",\"doctor\":\"اسم المحاضر\"}."
)


# تحديد مجلد تشغيل التطبيق.
def _base_dir():
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


# تحديد مجلد حفظ بيانات التطبيق.
def data_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "Jadwaly")
    os.makedirs(path, exist_ok=True)
    return path


# تحديد مواقع ملفات الإعدادات المحتملة.
def _config_paths():
    return [os.path.join(data_dir(), "jadwaly_config.json"), os.path.join(_base_dir(), "jadwaly_config.json")]


# قراءة معلومات مفتاح Gemini من مصادر الإعدادات.
def _load_key_info():
    """يرجع (المفتاح، المصدر). المصدر: env أو مسار الملف."""
    key = os.environ.get("GEMINI_API_KEY")
    if key and key.strip():
        return key.strip(), "env"
    for path in _config_paths():
        try:
            with open(path, encoding="utf-8") as f:
                key = str(json.load(f).get("gemini_api_key", "")).strip()
            if key:
                return key, path
        except (OSError, ValueError):
            continue
    return None, None


# قراءة مفتاح API الحالي.
def _load_key():
    return _load_key_info()[0]


# حفظ مفتاح Gemini لاستخدامه لاحقًا.
def save_key(key):
    """يحفظ المفتاح ويتأكد بقراءته مرة ثانية. يرفع استثناء إذا فشل الحفظ."""
    global _client
    path = _config_paths()[0]
    cfg = _read_config().copy()
    cfg["gemini_api_key"] = key.strip()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    with open(path, encoding="utf-8") as f:
        if json.load(f).get("gemini_api_key") != key.strip():
            raise OSError("تعذر التحقق من الملف بعد الحفظ")
    _client = None
    return path


# قراءة ملف الإعدادات.
def _read_config():
    for path in _config_paths():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return {}


# تحديث قيم محددة في الإعدادات.
def _update_config(**kw):
    path = _config_paths()[0]
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    cfg.update(kw)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


# تحديد نموذج Gemini المستخدم.
def current_model():
    return os.environ.get("GEMINI_MODEL") or _read_config().get("model") or DEFAULT_MODEL


# معرفة ما إذا كان النموذج المطلوب غير متاح.
def _is_missing_model(err):
    s = str(err).lower()
    return any(x in s for x in ("404", "not_found", "not found", "no longer available"))


# تمييز الأخطاء المؤقتة التي يمكن إعادة المحاولة بعدها.
def _is_transient_error(err):
    message = str(err).lower()
    return any(token in message for token in (
        "503", "504", "unavailable", "deadline_exceeded", "high demand",
        "timed out", "timeout", "connection reset", "502", "500",
    ))


# البحث عن النماذج المتاحة للحساب.
def _discover_models(client):
    """Get models actually available to this key; prefer lightweight text/multimodal Flash."""
    names = []
    try:
        for model in client.models.list():
            name = str(getattr(model, "name", "")).removeprefix("models/")
            actions = getattr(model, "supported_actions", None) or []
            if ("flash" in name.lower() and
                not any(part in name.lower() for part in
                        ("image", "tts", "live", "audio", "embed", "robotics", "computer")) and
                (not actions or "generateContent" in actions)):
                names.append(name)
    except Exception:
        pass
    return sorted(set(names), key=lambda name: (
        0 if "3.5" in name else 1 if "3" in name else 2,
        0 if "lite" in name else 1,
        name,
    ))


# إرسال الطلب إلى Gemini مع معالجة الأخطاء.
def generate(contents, config=None):
    """Generate with limited retries for 5xx and fallback for unavailable models."""
    client = get_client()
    if client is None:
        raise RuntimeError("no_key")
    selected = current_model()
    candidates = [selected]
    last_error = None
    for index in range(5):
        if index >= len(candidates):
            break
        model = candidates[index]
        for attempt in range(2):
            try:
                result = client.models.generate_content(model=model, contents=contents, config=config)
                if model != selected:
                    _update_config(model=model)
                return result
            except Exception as exc:
                last_error = exc
                if _is_transient_error(exc) and attempt == 0:
                    time.sleep(1.0 + random.random())
                    continue
                break
        if _is_missing_model(last_error) or _is_transient_error(last_error):
            if len(candidates) == 1:
                for alternative in _discover_models(client):
                    if alternative not in candidates:
                        candidates.append(alternative)
                        if len(candidates) >= 5:
                            break
        else:
            break
    if last_error is not None:
        raise last_error
    raise RuntimeError("No Gemini model available")


# إرجاع حالة مفتاح Gemini.
def key_status():
    key, source = _load_key_info()
    return {"has_key": bool(key), "source": "env" if source == "env" else ("file" if source else None),
            "path": None if source in (None, "env") else source}


# اختبار صلاحية مفتاح Gemini.
def test_key():
    """طلب صغير لـ Gemini للتأكد أن المفتاح مقبول. يرجع (ok, رسالة الخطأ)."""
    if get_client() is None:
        return False, "تعذر تشغيل مكتبة Gemini (google-genai غير مثبتة؟)"
    try:
        generate("رد بكلمة واحدة: تم")
        return True, ""
    except Exception as exc:
        msg = str(exc)[:300]
        if "ACCESS_TOKEN_TYPE_UNSUPPORTED" in msg:
            msg += " — حدّث المكتبة: pip install -U google-genai"
        return False, msg


_client = None


# تهيئة عميل Gemini.
def get_client():
    global _client
    if _client is None:
        key = _load_key()
        if not key:
            return None
        try:
            from google import genai
            from google.genai import types
            opts = types.HttpOptions(timeout=90000)
            _client = genai.Client(api_key=key, http_options=opts)  # يشمل مفاتيح AQ. من AI Studio
        except Exception as exc:  # المكتبة غير مثبتة أو المفتاح بصيغة خاطئة
            print("تعذر تفعيل Gemini:", exc)
            return None
    return _client


# التحقق من جاهزية الذكاء الاصطناعي.
def is_available():
    return get_client() is not None


# التحقق من وجود محتوى ظاهر في صفحة PDF.
def _page_has_visible_content(pix):
    """يعدّ الحبر الداكن مع تجاهل الشفافية حتى لا تُقبل صفحة بيضاء مع نقاط قليلة."""
    samples = pix.samples
    channels = pix.n
    color_channels = channels - (1 if pix.alpha else 0)
    pixel_count = pix.width * pix.height
    if not pixel_count or color_channels not in (1, 3):
        return False
    ink = 0
    stride = max(1, pixel_count // 250_000)  # عينة محدودة لتفادي مسح صور ضخمة ببطء
    for pixel in range(0, pixel_count, stride):
        offset = pixel * channels
        if pix.alpha and samples[offset + channels - 1] < 24:
            continue
        if color_channels == 1:
            luminance = samples[offset]
        else:
            luminance = (299 * samples[offset] + 587 * samples[offset + 1] + 114 * samples[offset + 2]) // 1000
        if luminance < 238:
            ink += 1
    sampled_pixels = (pixel_count + stride - 1) // stride
    return ink / max(sampled_pixels, 1) >= MIN_INK_RATIO


# تحويل الملف المرفوع إلى صور قابلة للتحليل.
def file_to_images(data, filename):
    """يفحص النوع والحجم والمحتوى، ثم يحول الصفحات غير البيضاء إلى صور PNG."""
    if not data:
        raise ValueError("الملف فارغ. اختر ملفًا يحتوي على جدول.")
    suffix = os.path.splitext(str(filename or ""))[1].lower()
    signatures = {
        ".pdf": data.startswith(b"%PDF-"),
        ".png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": data.startswith(b"\xff\xd8\xff"),
        ".jpeg": data.startswith(b"\xff\xd8\xff"),
    }
    if suffix not in signatures:
        raise ValueError("الصيغ المدعومة: PDF أو PNG أو JPG.")
    if not signatures[suffix]:
        raise ValueError("محتوى الملف لا يطابق امتداده. اختر PDF أو صورة صحيحة.")

    try:
        import pymupdf as fitz  # الاسم الجديد في PyMuPDF
    except ImportError:
        import fitz  # الاسم القديم

    filetype = "pdf" if suffix == ".pdf" else ("png" if suffix == ".png" else "jpeg")
    try:
        doc = fitz.open(stream=data, filetype=filetype)
    except Exception as exc:
        raise ValueError("تعذر فتح الملف. أعد حفظه بصيغة PDF أو PNG أو JPG ثم جرّب مرة أخرى.") from exc
    if not doc.page_count:
        raise ValueError("الملف لا يحتوي على صفحات.")
    if suffix == ".pdf" and doc.page_count > MAX_PAGES:
        raise ValueError(f"الحد الأقصى {MAX_PAGES} صفحات للملف الواحد. ارفع صفحات الجدول فقط.")

    pages = []
    try:
        for page in doc:
            scale = 2
            rect = page.rect
            if rect.width <= 0 or rect.height <= 0 or rect.width * rect.height * scale * scale > MAX_PIXELS:
                raise ValueError("أبعاد الصفحة كبيرة جدًا. قلّل دقة الملف أو ارفع صورة أصغر.")
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            if _page_has_visible_content(pix):
                pages.append((pix.tobytes("png"), "image/png"))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("تعذر معالجة الملف. أعد حفظه أو اختر ملفًا آخر.") from exc
    finally:
        doc.close()
    if not pages:
        raise ValueError("يبدو أن الملف فارغ أو صفحاته بيضاء. ارفع صفحة يظهر فيها الجدول.")
    return pages


# استخراج المحاضرات من الصور أو المستندات.
def extract_lectures(data, filename, prepared_images=None):
    """يرجع (lectures, skipped). يرفع استثناء عند فشل Gemini أو الملف."""
    client = get_client()
    if client is None:
        raise RuntimeError("no_key")
    from google.genai import types

    images = prepared_images if prepared_images is not None else file_to_images(data, filename)
    parts = [types.Part.from_bytes(data=img, mime_type=mime) for img, mime in images]
    response = generate(parts + [EXTRACT_PROMPT], types.GenerateContentConfig(response_mime_type="application/json", temperature=0))
    text = (response.text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    rows = json.loads(text)
    if isinstance(rows, dict):
        rows = rows.get("lectures") or rows.get("rows") or [rows]
    return normalize_extracted(rows)


# إرسال سؤال المستخدم مع بيانات الجدول إلى المساعد.
def chat(question, lectures, events=None, today=None):
    client = get_client()
    if client is None:
        raise RuntimeError("no_key")
    # Include every user-visible course detail. The old compact context discarded
    # course codes, section types, and instructors, so the assistant could not
    # answer common questions about them.
    compact = [
        {k: l.get(k, "") for k in (
            "code", "subject", "kind", "day", "start", "end", "room", "doctor", "credit_hours"
        )}
        for l in lectures or [] if isinstance(l, dict)
    ]
    analysis = analyze_schedule(lectures or [])
    prompt = (
        "أنت مساعد الشات داخل تطبيق جدولي لطالب جامعي. أجب بالعربية وبأسلوب واضح ومختصر.\n"
        "مصدر الحقيقة هو بيانات الجدول والأحداث أدناه فقط؛ لا تخترع محاضرة أو وقتًا أو قاعة. "
        "كل عنصر في الجدول يمثل لقاءً واحدًا في يوم واحد، والوقت بصيغة 24 ساعة. "
        "رموز الأيام في جدول الطالب: 1=الأحد، 2=الاثنين، 3=الثلاثاء، 4=الأربعاء، 5=الخميس. "
        "قد يتكرر اسم المادة في عدة عناصر لأنها تُعقد في أكثر من يوم. "
        "استخدم ملخص التحليل للأسئلة عن التعارضات والفراغات والساعات واليوم الأخف أو الأكثر ازدحامًا. "
        "إذا لم تتوفر المعلومة المطلوبة فقل إنها غير مسجلة. إذا كان الجدول فارغًا فاطلب من الطالب إضافته.\n"
        f"تاريخ اليوم عند الطالب: {today.isoformat() if today else 'غير متاح'}\n"
        f"لقاءات الجدول: {json.dumps(compact, ensure_ascii=False)}\n"
        f"تحليل الجدول: {json.dumps(analysis, ensure_ascii=False)}\n"
        f"المهام والأحداث: {json.dumps([{k: e.get(k, '') for k in ('title', 'kind', 'due', 'done', 'subject')} for e in (events or []) if isinstance(e, dict)], ensure_ascii=False)}\n"
        f"سؤال الطالب: {question}"
    )
    return generate(prompt).text.strip()

