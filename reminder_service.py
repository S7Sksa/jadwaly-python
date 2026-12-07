# شرح الملف: خدمة التنبيهات وإرسال إشعارات المحاضرات.
"""Persistent Windows lecture reminders and system-tray lifecycle."""
import datetime as dt
import json
import os
import threading
from zoneinfo import ZoneInfo

import core

VALID_MINUTES = {0, 15, 20, 30, 45, 60}
ZONE = ZoneInfo('Asia/Riyadh')
_lock = threading.RLock()
_state = {'enabled': False, 'minutes': 15, 'lectures': [], 'sent': {}}
_path = None


# تهيئة خدمة التنبيهات وتحميل البيانات المحفوظة.
def initialize(data_dir):
    global _path, _state
    _path = os.path.join(data_dir, 'lecture_reminders.json')
    try:
        with open(_path, encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            _state.update({k: data[k] for k in _state if k in data})
    except (OSError, ValueError):
        pass


# حفظ بيانات التنبيهات على القرص.
def _persist():
    if not _path:
        return
    temp = _path + '.tmp'
    with open(temp, 'w', encoding='utf-8') as f:
        json.dump(_state, f, ensure_ascii=False)
    os.replace(temp, _path)


# تحديث جدول المحاضرات وإعدادات التنبيه.
def update(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('lectures'), list):
        raise ValueError('بيانات الجدول غير صالحة')
    minutes = payload.get('minutes', 15)
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes not in VALID_MINUTES:
        raise ValueError('وقت التنبيه غير صالح')
    lectures = [l for l in payload['lectures'] if core.validate_lecture(l)]
    with _lock:
        _state['enabled'] = payload.get('enabled') is True
        _state['minutes'] = minutes
        _state['lectures'] = lectures[:1000]
        _persist()
    return {'saved': True, 'desktop': True}


# تحديد المحاضرات التي حان وقت تنبيهها.
def _due(now):
    """Select due lectures, including reminders shortly before midnight."""
    today = now.date()
    found = []
    for day_delta in (0, 1):
        lecture_date = today + dt.timedelta(days=day_delta)
        day_index = (lecture_date.weekday() + 1) % 7
        if day_index >= len(core.DAYS):
            continue
        for lecture in _state['lectures']:
            if lecture['day'] != core.DAYS[day_index]:
                continue
            start = core.to_minutes(lecture['start'])
            if start is None:
                continue
            begin = dt.datetime.combine(lecture_date, dt.time.min, ZONE) + dt.timedelta(minutes=start)
            alert = begin - dt.timedelta(minutes=_state['minutes'])
            # A 90-second tolerance avoids firing stale notifications after resume.
            if not alert <= now < alert + dt.timedelta(seconds=90):
                continue
            identity = '|'.join(str(lecture.get(k, '')) for k in ('subject','day','start','end','room'))
            key = f'{lecture_date.isoformat()}|{identity}|{_state["minutes"]}'
            if key not in _state['sent']:
                _state['sent'][key] = now.isoformat()
                found.append(lecture)
    return found


# إرسال إشعار نظام التشغيل للمحاضرة.
def notify(lecture, minutes):
    subject = str(lecture.get('subject', 'محاضرة'))
    title = 'جدولي - تنبيه محاضرة'
    when = 'الآن' if minutes == 0 else f'بعد {minutes} دقيقة'
    body = f'{subject} تبدأ {when} ({lecture.get("start", "")})'
    if lecture.get('kind'):
        body += f' - {lecture["kind"]}'
    if lecture.get('room') and core.normalize_lecture_kind(lecture.get('kind')) != 'عن بُعد':
        body += f' - القاعة {lecture["room"]}'
    try:
        from winotify import Notification
        toast = Notification(app_id='Jadwaly', title=title, msg=body, duration='long')
        toast.show()
    except Exception as exc:
        print('Windows notification failed:', exc)
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception as exc:
        print('Notification sound failed:', exc)


# تشغيل حلقة مراقبة التنبيهات في الخلفية.
def run(stop):
    while not stop.is_set():
        with _lock:
            now = dt.datetime.now(ZONE)
            due = _due(now) if _state['enabled'] else []
            if due:
                cutoff = (now.date() - dt.timedelta(days=2)).isoformat()
                _state['sent'] = {k:v for k,v in _state['sent'].items() if k[:10] >= cutoff}
                try:
                    _persist()
                except OSError as exc:
                    print('Could not save reminders:', exc)
            minutes = _state['minutes']
        for lecture in due:
            notify(lecture, minutes)
        stop.wait(10)

