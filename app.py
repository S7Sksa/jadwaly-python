# شرح الملف: نقطة تشغيل التطبيق ومسارات API التي تربط الواجهة بالخادم.
"""جدولي: خادم Flask + نافذة سطح مكتب (pywebview).

التشغيل:
    python app.py             # نافذة سطح مكتب
    python app.py --browser   # في المتصفح (للتطوير)
"""
import os
import socket
import sys
import threading
import time
import datetime as dt

from flask import Flask, jsonify, render_template, request

import ai
import core
import reminder_service


# تحديد المسار الصحيح للملفات عند التشغيل العادي أو بعد تجميع التطبيق.
def resource_path(rel):
    """يشتغل من المصدر ومن exe المبني بـ PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)

#اضافة بعض القيود او الشروط على الملفات عن طريق flask
app = Flask(__name__, template_folder=resource_path("templates"), static_folder=resource_path("static"))
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
ALLOWED = (".pdf", ".png", ".jpg", ".jpeg")


@app.errorhandler(413)
# إرجاع رسالة واضحة عندما يتجاوز الملف المرفوع الحجم المسموح.
def upload_too_large(_error):
    return jsonify({"message": "حجم الملف أكبر من الحد المسموح (8 ميجابايت). قلّل حجمه ثم أعد رفعه.",
                    "lectures": []}), 413


@app.route("/")
# عرض الصفحة الرئيسية للمستخدم.
def index():
    return render_template("index.html")



@app.post("/api/analyze")
# تحليل المحاضرات وإرجاع النتيجة للواجهة.
def analyze():
    data = request.get_json(silent=True) or {}
    return jsonify(core.analyze_schedule(data.get("lectures", [])))


@app.post("/api/upload-schedule")
@app.post("/api/upload-image")  # للتوافق مع النسخة القديمة
# استقبال ملف الجدول وتحويل محتواه إلى محاضرات.
def upload_schedule():
#التعامل مع الاخطاء    
    file = request.files.get("file") or request.files.get("image")
    if file is None or not file.filename:
        return jsonify({"message": "لم يتم اختيار ملف.", "lectures": []}), 400
    
    if not file.filename.lower().endswith(ALLOWED):
        return jsonify({"message": "الصيغ المدعومة: PDF أو PNG أو JPG.", "lectures": []}), 400
    
    data = file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return jsonify({"message": "حجم الملف أكبر من الحد المسموح (8 ميجابايت). قلّل حجمه ثم أعد رفعه.",
                        "lectures": []}), 413
    try:
        prepared_images = ai.file_to_images(data, file.filename)
    except ValueError as exc:
        return jsonify({"message": str(exc), "lectures": []}), 400
   #هل خدمات الذكاء الاصتناعي متاحه او لا 
    if not ai.is_available():
        return jsonify({"message": "قراءة الجدول تحتاج مفتاح Gemini. أضفه ثم أعد المحاولة، أو أدخل المحاضرات يدويًا.",
                        "lectures": []})
   #استخراج المحاضرات الفعلي 
    try:
        lectures, skipped = ai.extract_lectures(data, file.filename, prepared_images=prepared_images)
    except Exception as exc:
        return jsonify({"message": f"تعذرت قراءة الملف: {exc}", "lectures": []}), 500
    
    msg = f"تم استخراج {len(lectures)} محاضرة، راجعها قبل الإضافة."
    if skipped:
        msg += " تم تجاهل (بدون يوم/وقت): " + "، ".join(skipped)
    return jsonify({"message": msg, "lectures": lectures, "skipped": skipped})


@app.post("/api/chat")
# معالجة سؤال المستخدم للمساعد الذكي.
def chat():
    data = request.get_json(silent=True) or {}
    question = str(data.get("question", "")).strip()
    lectures = data.get("lectures", [])
    events = data.get("events", [])
    # نستخدم تاريخ جهاز الطالب؛ وقت الخادم قد يكون UTC ويغيّر معنى "اليوم" قرب منتصف الليل.
    try:
        today = dt.date.fromisoformat(str(data.get("today", "")))
    except ValueError:
        today = None
    if not question:
        return jsonify({"answer": "اكتب سؤالك أولًا.", "used_gemini": False})
    
    schedule_answer = core.answer_schedule_question(question, lectures, today=today)
    if schedule_answer:
        return jsonify({"answer": schedule_answer, "used_gemini": False})
    if ai.is_available():
        try:
            return jsonify({"answer": ai.chat(question, lectures, events, today=today), "used_gemini": True})
        except Exception as exc:
            print("Gemini chat failed:", exc)
    return jsonify({"answer": core.local_chat(question, lectures, events, today=today), "used_gemini": False})


@app.post("/api/parse-event")
# تحويل وصف المهمة المكتوب إلى موعد وبيانات منظمة.
def parse_event():
    data = request.get_json(silent=True) or {}
    return jsonify(core.parse_quick_event(str(data.get("text", ""))))


@app.get("/api/settings")
# إرجاع حالة إعدادات Gemini للواجهة.
def get_settings():
    return jsonify(ai.key_status())


@app.post("/api/settings")
# حفظ مفتاح Gemini بعد التحقق من البيانات.
def save_settings():
    key = str((request.get_json(silent=True) or {}).get("gemini_api_key", "")).strip()
    if len(key) < 20 or any(ch.isspace() for ch in key):
        return jsonify({"message": "المفتاح غير صالح، تأكد إنك نسخته كامل بدون مسافات."}), 400
    try:
        path = ai.save_key(key)
    except OSError as exc:
        return jsonify({"message": f"تعذر حفظ المفتاح على الجهاز: {exc}"}), 500
    ok, err = ai.test_key()
    if ok:
        msg = "تم حفظ المفتاح وتأكدت إنه شغال ✓"
    else:
        msg = f"انحفظ المفتاح لكن Gemini ما قبله: {err}"
    return jsonify({"message": msg, "has_key": True, "tested": ok, "path": path})


@app.get('/api/reminders/mode')
# إبلاغ الواجهة بحالة خدمة التنبيهات المكتبية.
def reminder_mode():
    return jsonify({'desktop': '--browser' not in sys.argv and sys.platform == 'win32'})


@app.post('/api/reminders/sync')
# مزامنة المحاضرات وإعدادات التنبيه مع خدمة الخلفية.
def sync_reminders():
    try:
        return jsonify(reminder_service.update(request.get_json(silent=True)))
    except (ValueError, OSError) as exc:
        return jsonify({'message': str(exc)}), 400


PREFERRED_PORT = 47831  # ثابت عشان localStorage مربوط بالمنفذ


# اختيار منفذ محلي متاح لتشغيل خادم Flask.
def _pick_port():
    for port in (PREFERRED_PORT, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue


_data_dir = ai.data_dir


# انتظار جاهزية الخادم قبل فتح النافذة.
def _wait_until_up(port, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)

# بدء الخادم وفتح واجهة التطبيق.

def main():
#تشغيل خدمة التنبيهات في الخلفية
    reminder_service.initialize(_data_dir())
    stop = threading.Event()
    if sys.platform == 'win32' and '--browser' not in sys.argv:
        threading.Thread(target=reminder_service.run, args=(stop,), daemon=True).start()
    port = _pick_port()
#اختيار المنفذ وتشغيل خادم Flask
    def run_server():
     app.run(
        host="127.0.0.1",
        port=port,
        debug=False,
        use_reloader=False
    )
    threading.Thread(
      target=run_server,
      daemon=True
    ).start()
#انتظار الخادم وإنشاء عنوان التطبيق
    _wait_until_up(port)
    url = f"http://127.0.0.1:{port}"
#تشغيل المشروع داخل المتصفح
    if "--browser" in sys.argv:
        import webbrowser
        webbrowser.open(url)
        threading.Event().wait()
#تشغيل المشروع كتطبيق سطح مكتب
    else:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True
        window = webview.create_window("جدولي - Jadwaly", url, width=1200, height=800)
        tray = None
        exiting = threading.Event()
#تجهيز أيقونة التطبيق بجانب الساعة
        if sys.platform == 'win32':
            try:
                import pystray
                from PIL import Image

                icon_file = resource_path('static/icon-180.png')
                icon_image = Image.open(icon_file).convert('RGBA')

                def restore(icon=None, item=None):
                    window.show()

                def quit_app(icon=None, item=None):
                    exiting.set()
                    stop.set()
                    if tray:
                        tray.stop()
                    window.destroy()

                def on_close():
                    if exiting.is_set():
                        return True
                    window.hide()
                    return False

                window.events.closing += on_close
                tray = pystray.Icon('Jadwaly', icon_image, 'جدولي - يعمل بالخلفية',
                                    menu=pystray.Menu(
                                        pystray.MenuItem('فتح جدولي', restore, default=True),
                                        pystray.MenuItem('خروج نهائي', quit_app)))
                tray.run_detached()
            except ImportError as exc:
                print('System tray unavailable:', exc)
        try:
            webview.start(private_mode=False, storage_path=_data_dir())
        finally:
            stop.set()
            if tray:
                tray.stop()

#نقطة بداية تشغيل البرنامج
if __name__ == "__main__":
    main()

