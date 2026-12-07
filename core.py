# شرح الملف: المنطق الأساسي للتحقق من المحاضرات وتحليل الجداول والمهام.
"""منطق جدول الساعات وتحليله والتعارضات وتطبيع البيانات المستخرجة."""
import datetime as _dt
import re

DAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس"]
# رموز الأيام في بوابة جامعة تبوك (EduGate): 1=الأحد ... 5=الخميس
DAY_CODES = {str(i + 1): d for i, d in enumerate(DAYS)}
DAY_NAMES = {
    "الأحد": ("الأحد", "الاحد", "أحد", "احد", "sunday", "sun"),
    "الاثنين": ("الاثنين", "الإثنين", "اثنين", "monday", "mon"),
    "الثلاثاء": ("الثلاثاء", "ثلاثاء", "tuesday", "tue", "tues"),
    "الأربعاء": ("الأربعاء", "الاربعاء", "أربعاء", "اربعاء", "wednesday", "wed"),
    "الخميس": ("الخميس", "خميس", "thursday", "thu", "thur", "thurs"),
}

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


# ---------- الوقت ----------
# تحويل الوقت إلى عدد دقائق لتسهيل المقارنة.
def to_minutes(value):
    """يحوّل HH:MM إلى دقائق من منتصف الليل، ويرجع None إذا الصيغة غلط."""
    if not isinstance(value, str):
        return None
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value.translate(_AR_DIGITS))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if h < 24 and mi < 60 else None


# تنسيق عدد الدقائق بصيغة وقت مقروءة.
def fmt_minutes(total):
    return f"{total // 60:02d}:{total % 60:02d}"


# استخراج بداية ونهاية المحاضرة من نص الوقت.
def parse_time_range(text):
    """'02:30 م - 03:45 م' -> ('14:30', '15:45') أو None."""
    if not text:
        return None
    if isinstance(text, dict):
        text = f"{text.get('start', '')} - {text.get('end', '')}"
    t = str(text).translate(_AR_DIGITS).casefold()
    t = re.sub(r"مساءً?|مساءا|مساء", "م", t)
    t = re.sub(r"صباحًا?|صباحا|صباح", "ص", t)
    t = re.sub(r"(?<![a-z])am(?![a-z])", "ص", t)
    t = re.sub(r"(?<![a-z])pm(?![a-z])", "م", t)
    found = re.findall(r"(\d{1,2})\s*:\s*(\d{2})\s*([صم])?", t)
    if len(found) < 2:
        return None
    (h1, m1, p1), (h2, m2, p2) = found[0], found[1]
    h1, m1, h2, m2 = int(h1), int(m1), int(h2), int(m2)

    # دالة مساعدة ضمن معالجة البيانات أو تنفيذ خطوات هذه الوحدة.
    def conv(h, marker):
        if marker == "م" and h < 12:
            return h + 12
        if marker == "ص" and h == 12:
            return 0
        return h

    end = conv(h2, p2) * 60 + m2
    if p1:
        start = conv(h1, p1) * 60 + m1
    else:
        # البداية بدون ص/م: نجرب علامة النهاية، وإذا تجاوزت النهاية نرجع للأصل
        start = conv(h1, p2) * 60 + m1
        if start >= end:
            start = h1 * 60 + m1
    # RTL table cells are sometimes transcribed in visual order, which can
    # reverse the endpoints. University classes do not span midnight, so
    # normalize that common reversal instead of dropping the whole row.
    if start >= end:
        start, end = end, start
    if not (0 <= start < end < 24 * 60 and m1 < 60 and m2 < 60):
        return None
    return fmt_minutes(start), fmt_minutes(end)


# توحيد مسميات المحاضرات الافتراضية عند استيراد الجداول.
# توحيد أنواع المحاضرات بما فيها المحاضرات عن بُعد.
def normalize_lecture_kind(kind):
    value = str(kind or "نظري").strip() or "نظري"
    if value.lower() in {"عن بعد", "عن بُعد", "اونلاين", "أونلاين", "online", "remote", "virtual", "افتراضي", "افتراضية"}:
        return "عن بُعد"
    return value


# ---------- التحقق ----------
# التحقق من صحة بيانات المحاضرة قبل تحليلها.
def validate_lecture(lec):
    """صالحة إذا فيها مادة ويوم معروف ووقت بداية والنهاية والنهاية بعد البداية."""
    if not isinstance(lec, dict):
        return False
    if not str(lec.get("subject", "")).strip() or lec.get("day") not in DAYS:
        return False
    s, e = to_minutes(lec.get("start")), to_minutes(lec.get("end"))
    return s is not None and e is not None and e > s


# ---------- التحليل ----------
# تحليل الجدول لاكتشاف التعارضات والإحصاءات.
def analyze_schedule(lectures):
    valid = [l for l in (lectures or []) if validate_lecture(l)]
    per_day = {d: [] for d in DAYS}
    for l in valid:
        per_day[l["day"]].append(
            {"subject": l["subject"], "s": to_minutes(l["start"]), "e": to_minutes(l["end"])}
        )

    daily, conflicts, gaps = [], [], []
    for day in DAYS:
        items = sorted(per_day[day], key=lambda x: (x["s"], x["e"]))
        minutes = sum(i["e"] - i["s"] for i in items)
        daily.append({"day": day, "lectures": len(items), "hours": round(minutes / 60, 2)})
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                if b["s"] < a["e"]:
                    conflicts.append({
                        "day": day, "first": a["subject"], "second": b["subject"],
                        "first_start": fmt_minutes(a["s"]), "first_end": fmt_minutes(a["e"]),
                        "second_start": fmt_minutes(b["s"]), "second_end": fmt_minutes(b["e"]),
                        "overlap_minutes": min(a["e"], b["e"]) - b["s"],
                    })
        latest_end = None
        for it in items:
            if latest_end is not None and it["s"] > latest_end:
                gaps.append({"day": day, "start": fmt_minutes(latest_end),
                             "end": fmt_minutes(it["s"]), "minutes": it["s"] - latest_end})
            latest_end = it["e"] if latest_end is None else max(latest_end, it["e"])

    total_hours = round(sum(d["hours"] for d in daily), 2)
    busiest = max(daily, key=lambda d: (d["hours"], d["lectures"])) if valid else None
    free_day = min(daily, key=lambda d: (d["hours"], -DAYS.index(d["day"]))) if valid else None
    longest_gap = max(gaps, key=lambda g: g["minutes"]) if gaps else None

    pressure = "مرتفع" if total_hours > 20 else "متوسط" if total_hours > 12 else "منخفض"

    suggestions = []
    if not valid:
        suggestions.append("أضف محاضراتك ليظهر التحليل.")
    else:
        if conflicts:
            c = conflicts[0]
            suggestions.append(f"عندك تعارض يوم {c['day']} بين {c['first']} و{c['second']}.")
        if busiest["hours"] >= 5:
            suggestions.append(f"يوم {busiest['day']} مزدحم ({busiest['hours']} ساعات)، لا تحط عليه مهام ثقيلة.")
        if free_day["hours"] == 0:
            suggestions.append(f"يوم {free_day['day']} فاضي بالكامل، مناسب للمذاكرة والمشروع.")
        if longest_gap and longest_gap["minutes"] >= 90:
            suggestions.append(
                f"فراغ طويل يوم {longest_gap['day']} من {longest_gap['start']} إلى {longest_gap['end']}، استغله للمذاكرة.")
        if pressure == "مرتفع":
            suggestions.append("ساعات الجدول مرتفعة، خذ فترات راحة كافية.")
        if not suggestions:
            suggestions.append("جدولك متوازن، راجع محاضراتك أولًا بأول.")

    return {
        "total_hours": total_hours,
        "busiest": {"day": busiest["day"] if busiest else "-",
                    "lectures": busiest["lectures"] if busiest else 0},
        "pressure": pressure,
        "best_day": free_day["day"] if free_day else "-",
        "longest_gap": longest_gap,
        "gaps": gaps,
        "conflicts": conflicts,
        "daily": daily,
        "suggestions": suggestions,
    }


# ---------- الشات المحلي ----------
# الإجابة عن الأسئلة المرتبطة بالجدول.
def answer_schedule_question(question, lectures, today=None):
    """إجابات مؤكدة لأسئلة الجدول الشائعة قبل إرسال السؤال إلى Gemini."""
    q = (question or "").translate(_AR_DIGITS).casefold()
    valid = [l for l in (lectures or []) if validate_lecture(l)]
    analysis = analyze_schedule(valid)

    # دالة مساعدة ضمن معالجة البيانات أو تنفيذ خطوات هذه الوحدة.
    def has(*words):
        return any(word in q for word in words)

    wants_schedule = has("محاضرة", "محاضرات", "جدول", "دوام", "عندي", "وش", "ايش", "متى")
    asks_about_event = has("واجب", "مهام", "مهمة", "اختبار", "امتحان", "تسليم", "فعالية", "موعد")
    if (wants_schedule and not asks_about_event and not valid
            and has("اليوم", "الحين", "هاليوم", "بكرة", "بكرا", "باكر", "غدا", "غدًا", "غداً", "يوم", "رقم")):
        return "ما عندي جدول محاضرات مسجل للحين. أضف جدولك أولًا وبعدها أقدر أقول لك وش عندك بكل يوم."
    if wants_schedule and not asks_about_event and has("اليوم", "الحين", "هاليوم"):
        date = today or _dt.date.today()
        # Python: Monday=0; جدول التطبيق يبدأ بالأحد.
        weekday_index = (date.weekday() + 1) % 7
        day = DAYS[weekday_index] if weekday_index < len(DAYS) else None
        if day is None:
            return f"اليوم {('الجمعة' if weekday_index == 5 else 'السبت')}، وما عندك محاضرات مسجلة في هذا اليوم."
        rows = [l for l in valid if l["day"] == day]
        return f"محاضراتك اليوم ({day}): {describe_lectures(rows)}" if rows else f"ما عندك محاضرات اليوم ({day})."

    if wants_schedule and not asks_about_event and has("بكرة", "بكرا", "باكر", "غدا", "غدًا", "غداً"):
        date = (today or _dt.date.today()) + _dt.timedelta(days=1)
        weekday_index = (date.weekday() + 1) % 7
        day = DAYS[weekday_index] if weekday_index < len(DAYS) else None
        if day is None:
            return f"بكرة {('الجمعة' if weekday_index == 5 else 'السبت')}، وما عندك محاضرات مسجلة في هذا اليوم."
        rows = [l for l in valid if l["day"] == day]
        date_label = date.strftime("%Y-%m-%d")
        return (f"محاضراتك بكرة ({day}، {date_label}): {describe_lectures(rows)}"
                if rows else f"ما عندك محاضرات بكرة ({day}، {date_label}).")

    # أرقام EduGate هي: 1 الأحد، 2 الاثنين، 3 الثلاثاء، 4 الأربعاء، 5 الخميس.
    # لا نفسر أي رقم منفرد كي لا نخلط رمز المادة أو الوقت مع رقم اليوم.
    day_number = re.search(r"(?:يوم|اليوم|رقم)\s*([1-5])\b", q)
    numbered_day = DAY_CODES.get(day_number.group(1)) if day_number else None
    named_days = [day for day, aliases in DAY_NAMES.items()
                  if any(alias.casefold() in q for alias in aliases)]
    requested_days = list(dict.fromkeys(([numbered_day] if numbered_day else []) + named_days))
    if wants_schedule and not asks_about_event and requested_days:
        day = requested_days[0]
        rows = [l for l in valid if l["day"] == day]
        day_code = next((code for code, name in DAY_CODES.items() if name == day), "")
        return (f"محاضرات يوم {day_code} ({day}): {describe_lectures(rows)}"
                if rows else f"ما عندك محاضرات مسجلة يوم {day_code} ({day}).")

    if has("تعارض", "تضارب", "يتعارض"):
        if not analysis["conflicts"]:
            return "لا يظهر أي تعارض في جدولك."
        return "؛ ".join(
            f"يوم {c['day']}: {c['first']} مع {c['second']} (التداخل {c['overlap_minutes']} دقيقة)"
            for c in analysis["conflicts"]
        )

    if has("فراغ", "فاضي", "فاضية", "فضاوة"):
        if not valid:
            return "أضف جدولك أولًا عشان أقدر أحدد أوقات الفراغ."
        if not analysis["longest_gap"]:
            return "ما فيه فراغات بين محاضراتك المسجلة."
        gaps_by_day = {}
        for gap in analysis["gaps"]:
            gaps_by_day.setdefault(gap["day"], []).append(gap)
        details = []
        for day in DAYS:
            for gap in gaps_by_day.get(day, []):
                hours, minutes = divmod(gap["minutes"], 60)
                duration = (f"{hours} ساعة" if hours else "") + (f" و{minutes} دقيقة" if hours and minutes else f"{minutes} دقيقة" if minutes else "")
                details.append(f"{day} من {gap['start']} إلى {gap['end']} ({duration})")
        return "أوقات الفراغ بين محاضراتك: " + "؛ ".join(details)

    return None


# تحويل بيانات المحاضرات إلى وصف نصي.
def describe_lectures(items):
    if not items:
        return "ما عندك محاضرات مسجلة."
    descriptions = []
    for l in sorted(items, key=lambda item: to_minutes(item["start"])):
        details = f"{l['subject']} من {l['start']} إلى {l['end']}"
        if l.get("code"):
            details += f"، رمزها {l['code']}"
        if l.get("room"):
            details += f"، القاعة {l['room']}"
        if l.get("doctor"):
            details += f"، المحاضر {l['doctor']}"
        descriptions.append(details)
    return "؛ ".join(descriptions)


# إنتاج رد محلي عند عدم استخدام Gemini.
def local_chat(question, lectures, events=None, today=None):
    q = (question or "").translate(_AR_DIGITS)
    schedule_answer = answer_schedule_question(question, lectures, today=today)
    if schedule_answer:
        return schedule_answer
    a = analyze_schedule(lectures)
    has_data = any(validate_lecture(l) for l in (lectures or []))

    # دالة مساعدة ضمن معالجة البيانات أو تنفيذ خطوات هذه الوحدة.
    def has(*words):
        return any(w in q for w in words)

    # دالة مساعدة ضمن معالجة البيانات أو تنفيذ خطوات هذه الوحدة.
    def describe(items):
        return "؛ ".join(
            f"{l['subject']} يوم {l['day']} من {l['start']} إلى {l['end']}"
            + (f"، القاعة {l['room']}" if l.get("room") else "")
            + (f"، {l['kind']}" if l.get("kind") else "")
            + (f"، الدكتور {l['doctor']}" if l.get("doctor") else "")
            for l in sorted(items, key=lambda x: (DAYS.index(x["day"]), to_minutes(x["start"])))
        )

    valid = [l for l in (lectures or []) if validate_lecture(l)]
    # Answer course-specific and day-specific questions from the actual saved
    # meeting rows, even when Gemini is not configured.
    matching = [l for l in valid if str(l["subject"]).casefold() in q.casefold()]
    if matching:
        if has("قاعة", "وين", "مكان"):
            rooms = [f"{l['day']}: {l.get('room') or 'القاعة غير مسجلة'}" for l in matching]
            return f"قاعات {matching[0]['subject']}: " + "؛ ".join(rooms)
        if has("دكتور", "دكتورة", "محاضر", "محاضرة", "متى", "وقت", "ساعة"):
            return describe(matching)
    matched_days = [d for d in DAYS if d in q]
    if matched_days and has("محاضر", "جدول", "عندي", "دوامي", "يوم"):
        day_rows = [l for l in valid if l["day"] in matched_days]
        return describe(day_rows) if day_rows else f"ما عندك محاضرات يوم {matched_days[0]}."
    if has("جدولي", "محاضراتي", "محاضرات", "دوامي") and has_data:
        return describe(valid)

    if has("تعارض", "تضارب", "يتعارض"):
        if not a["conflicts"]:
            return "لا يظهر أي تعارض في جدولك."
        return "؛ ".join(f"يوم {c['day']}: {c['first']} مع {c['second']}" for c in a["conflicts"])
    if has("واجب", "مهام", "مهمة", "اختبار", "موعد", "تسليم", "فعالية", "حدث"):
        upcoming = upcoming_events(events)
        if not upcoming:
            return "ما عندك مهام أو أحداث قادمة."
        return "؛ ".join(f"{e['title']} ({e['kind']}) — {e['when']}" for e in upcoming[:5])
    if not has_data:
        return "ما عندي محاضرات بعد، أضف جدولك وبعدها اسألني."
    if has("فراغ", "فاضي", "فاضية"):
        g = a["longest_gap"]
        return (f"أطول فراغ يوم {g['day']} من {g['start']} إلى {g['end']}."
                if g else "ما فيه فراغات بين محاضراتك.")
    if has("مذاكر", "ادرس", "أدرس", "دراسة"):
        return f"أفضل يوم للمذاكرة هو {a['best_day']} لأنه أخف أيامك."
    if has("ازدحام", "زحمة", "زحمه", "مزدحم", "اكثر يوم", "أكثر يوم"):
        return f"أكثر يوم ازدحامًا هو {a['busiest']['day']} ({a['busiest']['lectures']} محاضرات)."
    if has("ساعات", "ساعة", "كم"):
        return f"إجمالي ساعات محاضراتك {a['total_hours']} ساعة أسبوعيًا."
    if has("ضغط"):
        return f"مستوى ضغط جدولك {a['pressure']}."
    return " ".join(a["suggestions"])


# ---------- تطبيع ناتج Gemini ----------
# تنظيف المحاضرات المستخرجة من ملفات أو صور.
def normalize_extracted(rows):
    """يحوّل الصفوف الخام (كما في الصورة) إلى محاضرات جاهزة. يرجع (lectures, skipped).

    الحقول المتوقعة لكل صف: code, subject, kind, credit_hours, days, time, room, doctor.
    التحويل (رموز الأيام، الساعات المعتمدة، ص/م) يتم هنا بكود قابل للاختبار وليس داخل النموذج.
    """
    lectures, skipped, seen = [], [], set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        subject = str(row.get("subject") or "").strip()
        raw_days = row.get("days") or row.get("day") or row.get("day_codes") or row.get("weekdays") or ""
        if isinstance(raw_days, (list, tuple, set)):
            raw_days = " ".join(map(str, raw_days))
        days_text = str(raw_days).translate(_AR_DIGITS).casefold()
        digits = re.findall(r"[1-5]", days_text)
        days = [DAY_CODES[d] for d in dict.fromkeys(digits) if d in DAY_CODES]
        for day, aliases in DAY_NAMES.items():
            if day not in days and any(alias.casefold() in days_text for alias in aliases):
                days.append(day)
        raw_time = row.get("time") or row.get("time_range") or row.get("timeRange") or row.get("الوقت")
        if not raw_time and (row.get("start") or row.get("end")):
            raw_time = {"start": row.get("start", ""), "end": row.get("end", "")}
        span = parse_time_range(raw_time)
        
        # قراءة الساعات المعتمدة من العمود المستخرج أو تعيين 3 ساعات كافتراضي
        try:
            credit_hours = int(str(row.get("credit_hours") or "3").translate(_AR_DIGITS))
        except (ValueError, TypeError):
            credit_hours = 3

        if not subject or not days or not span:
            skipped.append(subject or str(row.get("code") or "؟"))
            continue
        for day in days:
            uncertain = row.get("uncertain_fields") or []
            if not isinstance(uncertain, (list, tuple, set)):
                uncertain = []
            lec = {
                "subject": subject, "day": day, "start": span[0], "end": span[1],
                "credit_hours": credit_hours,
                "room": str(row.get("room") or "").strip(),
                "doctor": str(row.get("doctor") or "").strip(),
                "kind": normalize_lecture_kind(row.get("kind")),
                "code": str(row.get("code") or "").strip(),
                "uncertain_fields": [str(field).strip().casefold() for field in uncertain
                                     if str(field).strip().casefold() in {"subject", "days", "time", "room", "doctor", "code"}],
            }
            key = (lec["subject"], lec["day"], lec["start"])
            if key not in seen and validate_lecture(lec):
                seen.add(key)
                lectures.append(lec)
    return lectures, skipped


# ---------- الأحداث والمهام ----------
_WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


# ترتيب الأحداث والمهام القادمة.
def upcoming_events(events):
    """المهام غير المنتهية مرتبة بالأقرب، كل عنصر فيه نص 'when' جاهز للعرض."""
    out = []
    for e in events or []:
        try:
            due = _dt.datetime.fromisoformat(str(e.get("due")))
        except (ValueError, TypeError, AttributeError):
            continue
        if e.get("done"):
            continue
        out.append({"title": str(e.get("title", "")), "kind": str(e.get("kind", "تذكير")), "_due": due,
                    "when": f"{_WEEKDAYS[due.weekday()]} {due:%H:%M}"})
    out.sort(key=lambda x: x["_due"])
    return out


_KIND_WORDS = [
    ("اختبار", ("اختبار", "امتحان", "كويز", "ميدتيرم", "فاينل")),
    ("واجب", ("واجب", "تكليف", "هومورك")),
    ("تسليم", ("تسليم", "مشروع", "بروجكت")),
    ("حدث جامعي", ("حدث", "فعالية", "فعاليه", "ندوة", "ورشة", "حفل", "محاضرة عامة")),
]
_REL_UNITS = {
    "نصف ساعة": (30, 1), "دقيقة": (1, 1), "دقيقتين": (1, 2), "دقائق": (1, 1),
    "ساعة": (60, 1), "ساعتين": (60, 2), "ساعات": (60, 1),
    "يوم": (1440, 1), "يومين": (1440, 2), "أيام": (1440, 1), "ايام": (1440, 1),
    "أسبوع": (10080, 1), "اسبوع": (10080, 1), "أسبوعين": (10080, 2), "اسبوعين": (10080, 2),
    "أسابيع": (10080, 1), "اسابيع": (10080, 1),
}
_REL_RE = re.compile(
    r"بعد\s*(\d+)?\s*(نصف ساعة|دقيقتين|دقيقة|دقائق|ساعتين|ساعة|ساعات|يومين|يوم|أيام|ايام|"
    r"أسبوعين|اسبوعين|أسبوع|اسبوع|أسابيع|اسابيع)")
_DAY_RE = re.compile(r"(بكرة|بكره|غدا|غداً|غدًا|اليوم)")
_AT_RE = re.compile(r"الساعة\s*(\d{1,2})(?::(\d{2}))?\s*(صباحا|صباحًا|مساء|مساءً|ص|م)?")


# فهم الموعد المكتوب باللغة الطبيعية.
def parse_quick_event(text, now=None):
    """'واجب قواعد بيانات بعد يومين' -> {title, kind, due}. due=None إذا ما فهمنا الوقت."""
    now = (now or _dt.datetime.now()).replace(second=0, microsecond=0)
    t = (text or "").translate(_AR_DIGITS).strip()
    kind = "تذكير"
    for k, words in _KIND_WORDS:
        if any(w in t for w in words):
            kind = k
            break
    due, rest = None, t
    m = _REL_RE.search(t)
    if m:
        mult, default = _REL_UNITS[m.group(2)]
        due = now + _dt.timedelta(minutes=mult * (int(m.group(1)) if m.group(1) else default))
        rest = t.replace(m.group(0), " ")
    else:
        d = _DAY_RE.search(t)
        if d:
            hh, mm = (23, 59) if kind in ("واجب", "تسليم") else (9, 0)
            at = _AT_RE.search(t)
            if at:
                hh, mm, marker = int(at.group(1)), int(at.group(2) or 0), at.group(3) or ""
                if marker.startswith("م") or (not marker and hh <= 6):
                    hh = hh + 12 if hh < 12 else hh
                elif marker.startswith("ص") and hh == 12:
                    hh = 0
                rest = rest.replace(at.group(0), " ")
            rest = rest.replace(d.group(0), " ")
            day = now.date() + _dt.timedelta(days=0 if d.group(1) == "اليوم" else 1)
            if 0 <= hh < 24 and 0 <= mm < 60:
                due = _dt.datetime.combine(day, _dt.time(hh, mm))
    title = re.sub(r"\s+", " ", rest).strip()
    title = re.sub(r"^(عندي|عندنا)\s+", "", title).strip() or kind
    return {"title": title, "kind": kind, "due": due.strftime("%Y-%m-%dT%H:%M") if due else None}
