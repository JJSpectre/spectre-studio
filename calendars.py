"""Planner step 4 (user, 2026-12-14): the user's own calendars over CalDAV. iCloud first. Standard library only.

4a reads: Coming up, the next two weeks of events. It signs in with the iCloud address and app-specific
password already kept for mail (Windows Credential Manager, via mail.py); the password is never written to a
file or sent anywhere but the calendar server. Event text is untrusted: only the title, times, place and
calendar name are passed on, and only ever shown as text.

4b writes, only when the user clicks a mail suggestion's button: Add to calendar puts one new event in the first
calendar and never replaces one; Move the event changes one event from Coming up, only if nobody changed it since.
Nothing is ever deleted.
"""
import base64
import re
import uuid
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import mail

SERVERS = {"icloud": {"name": "iCloud", "url": "https://caldav.icloud.com/",
                      "hosts": re.compile(r"(p\d+-)?caldav\.icloud\.com")}}
DAYS = 14             # how far ahead Coming up looks
MAX_EVENTS = 60       # events kept for the page
MAX_BYTES = 4_000_000  # the most one calendar reply may be
DAV, CALDAV = "{DAV:}", "{urn:ietf:params:xml:ns:caldav}"


class CalendarProblem(ValueError):
    """A user-facing calendar error."""


class _NoRedirects(HTTPRedirectHandler):
    """Redirects are followed by hand (_follow), so each one is checked and keeps its method."""

    def redirect_request(self, *args):
        return None


_OPENER = build_opener(_NoRedirects)


def _server(kind):
    if kind not in SERVERS:
        raise CalendarProblem("Choose a calendar account.")
    return SERVERS[kind]


def _follow(current, location):
    """Where a redirect may go: the same scheme and one of the account's own calendar hosts (iCloud keeps each
    account on a numbered partition host). Anything else stops, so the password never goes elsewhere."""
    target = urljoin(current, location)
    here, there = urlsplit(current), urlsplit(target)
    allowed = next((server["hosts"] for server in SERVERS.values()
                    if urlsplit(server["url"]).hostname == here.hostname or server["hosts"].fullmatch(here.hostname or "")),
                   None)
    same_host = (there.hostname, there.port) == (here.hostname, here.port)
    if there.scheme != here.scheme or not (same_host or (allowed and allowed.fullmatch(there.hostname or ""))):
        raise CalendarProblem("The calendar server sent Spectre Studio somewhere unexpected, so it stopped.")
    return target


def _send(kind, credentials, method, url, body="", headers=None):
    """One request to the calendar server. Returns (the reply's bytes, the address that answered, its ETag)."""
    name = _server(kind)["name"]
    token = base64.b64encode(f"{credentials[0]}:{credentials[1]}".encode("utf-8")).decode("ascii")
    for _ in range(4):
        request = Request(url, data=body.encode("utf-8") if method != "GET" else None, method=method,
                          headers={"Authorization": "Basic " + token, **(headers or {})})
        try:
            with _OPENER.open(request, timeout=30) as answer:
                data = answer.read(MAX_BYTES + 1)
                etag = answer.headers.get("ETag")
        except HTTPError as error:
            if error.code in (301, 302, 307, 308) and error.headers.get("Location"):
                url = _follow(url, error.headers["Location"])
                continue
            if error.code in (401, 403):
                raise CalendarProblem(f"{name} Calendar didn't accept the sign-in. {mail.SERVERS[kind]['password']}") from None
            if error.code == 412:
                raise CalendarProblem(f"That event changed in {name} Calendar since the Planner read it, so it was "
                                      "left as it is. Reload the Planner and try again.") from None
            raise CalendarProblem(f"{name} Calendar answered with an error ({error.code}). Try again later.") from None
        except (URLError, OSError):
            raise CalendarProblem(f"Couldn't reach {name} Calendar. Check the internet connection.") from None
        if len(data) > MAX_BYTES:
            raise CalendarProblem(f"{name} Calendar sent more than Spectre Studio reads at once.")
        return data, url, etag
    raise CalendarProblem(f"{name} Calendar redirected too many times.")


def _request(kind, credentials, method, url, body="", depth="0"):
    """One CalDAV query. Returns (parsed XML, the address that answered)."""
    data, url, _ = _send(kind, credentials, method, url, body,
                         {"Depth": depth, "Content-Type": "application/xml; charset=utf-8"})
    try:
        return ElementTree.fromstring(data), url
    except ElementTree.ParseError:
        raise CalendarProblem(f"{_server(kind)['name']} Calendar sent a reply Spectre Studio couldn't read.") from None


def _href(tree, prop):
    found = tree.find(f".//{prop}/{DAV}href")
    if found is None or not (found.text or "").strip():
        return None
    return found.text.strip()


def _credentials(kind):
    server = _server(kind)
    saved = mail.VAULT.load(mail._target(kind))
    if kind not in mail._saved() or saved is None:
        raise CalendarProblem(f"Connect {server['name']} mail first. The calendar uses the same app-specific password.")
    return saved


def _calendars(kind, credentials):
    """The account's calendars that hold events: (address, name)."""
    start = _server(kind)["url"]
    name = _server(kind)["name"]
    tree, url = _request(kind, credentials, "PROPFIND", start, '<?xml version="1.0"?><d:propfind xmlns:d="DAV:">'
                         "<d:prop><d:current-user-principal/></d:prop></d:propfind>")
    principal = _href(tree, f"{DAV}current-user-principal")
    if not principal:
        raise CalendarProblem(f"{name} Calendar didn't say where your calendars are.")
    tree, url = _request(kind, credentials, "PROPFIND", _follow(url, principal),
                         '<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                         "<d:prop><c:calendar-home-set/></d:prop></d:propfind>")
    home = _href(tree, f"{CALDAV}calendar-home-set")
    if not home:
        raise CalendarProblem(f"{name} Calendar didn't say where your calendars are.")
    home = _follow(url, home)
    tree, url = _request(kind, credentials, "PROPFIND", home,
                         '<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                         "<d:prop><d:resourcetype/><d:displayname/><c:supported-calendar-component-set/></d:prop>"
                         "</d:propfind>", depth="1")
    found = []
    for item in tree.findall(f"{DAV}response"):
        href = (item.findtext(f"{DAV}href") or "").strip()
        if not href or item.find(f".//{DAV}resourcetype/{CALDAV}calendar") is None:
            continue
        kinds = {comp.get("name") for comp in item.iter(f"{CALDAV}comp")}
        if kinds and "VEVENT" not in kinds:
            continue   # a reminders list, not a calendar
        found.append((_follow(url, href), (item.findtext(f".//{DAV}displayname") or "Calendar").strip()[:80]))
    return found


def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _unescape(value):
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def _when(params, value):
    """(ISO date or date-time, whether it's a whole day), or None if it can't be read."""
    try:
        if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", value):
            return date(int(value[:4]), int(value[4:6]), int(value[6:8])).isoformat(), True
        moment = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    except ValueError:
        return None
    if value.endswith("Z"):
        return moment.replace(tzinfo=timezone.utc).isoformat(), False
    return moment.isoformat(), False   # a local time; the server expands times to UTC when asked


def parse_ics(text):
    """The VEVENTs in iCalendar text: uid, title, start, end, all_day, where. Damaged events are skipped."""
    events, current = [], None
    for line in _unfold(text if isinstance(text, str) else ""):
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT":
            if current is not None and current.get("start"):
                events.append({"uid": current.get("uid", ""), "title": current.get("title", "(no title)"),
                               "start": current["start"][0], "end": (current.get("end") or current["start"])[0],
                               "all_day": current["start"][1], "where": current.get("where", "")})
            current = None
            continue
        if current is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, _, params = head.partition(";")
        name = name.upper()
        if name == "UID":
            current["uid"] = value.strip()[:300]
        elif name == "SUMMARY":
            current["title"] = " ".join(_unescape(value).split())[:200] or "(no title)"
        elif name == "LOCATION":
            current["where"] = " ".join(_unescape(value).split())[:200]
        elif name in ("DTSTART", "DTEND"):
            moment = _when(params, value.strip())
            if moment:
                current["start" if name == "DTSTART" else "end"] = moment
    return events


def coming_up(kind, now=None, days=DAYS):
    """Events in the account's calendars from now for `days` days, soonest first. Only reads."""
    server = _server(kind)
    credentials = _credentials(kind)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    start, end = now.strftime("%Y%m%dT%H%M%SZ"), (now + timedelta(days=days)).strftime("%Y%m%dT%H%M%SZ")
    query = ('<?xml version="1.0"?><c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
             f'<d:prop><d:getetag/><c:calendar-data><c:expand start="{start}" end="{end}"/></c:calendar-data></d:prop>'
             '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
             f'<c:time-range start="{start}" end="{end}"/></c:comp-filter></c:comp-filter></c:filter>'
             "</c:calendar-query>")
    events = []
    for address, title in _calendars(kind, credentials):
        tree, url = _request(kind, credentials, "REPORT", address, query, depth="1")
        for item in tree.iter(f"{DAV}response"):
            # 4b: which file and version this is, so Move changes that event and only if nobody changed it since.
            href, etag = (item.findtext(f"{DAV}href") or "").strip(), (item.findtext(f".//{DAV}getetag") or "").strip()
            for event in parse_ics(item.findtext(f".//{CALDAV}calendar-data") or ""):
                events.append({"title": event["title"], "start": event["start"], "end": event["end"],
                               "all_day": event["all_day"], "where": event["where"], "calendar": title,
                               "account": server["name"], "href": _follow(url, href) if href else "", "etag": etag})

    def order(event):
        # A whole day, or a time without a zone, starts at that local time on this PC.
        parsed = datetime.fromisoformat(event["start"])
        return parsed if parsed.tzinfo else parsed.astimezone()

    return sorted(events, key=order)[:MAX_EVENTS]


# ---- 4b: writing, only when the user clicks a suggestion's button. Never deletes. ----

def _local(when):
    """A Planner time ("2026-12-18T23:59", this PC's zone) as UTC."""
    try:
        if not isinstance(when, str) or len(when) != 16:
            raise ValueError
        return datetime.strptime(when, "%Y-%m-%dT%H:%M").astimezone().astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError):
        raise CalendarProblem("Choose a date and time for the event.") from None


def _escape(text):
    return text.replace("\\", "\\\\").replace(";", "\;").replace(",", "\\,")


def _fold(line):
    """iCalendar lines are folded at 75 characters; a folded line goes on after a line break and a space."""
    return "\r\n ".join(line[start:start + 74] for start in range(0, max(len(line), 1), 74))


def _stamp(moment):
    return moment.strftime("%Y%m%dT%H%M%SZ")


def add_event(kind, title, when, minutes=60):
    """Put one new event in the account's first calendar. Never replaces an event that's already there."""
    start = _local(when)
    if not isinstance(title, str) or not title.strip():
        raise CalendarProblem("Give the event a title.")
    title = " ".join(title.split())[:200]
    credentials = _credentials(kind)
    found = _calendars(kind, credentials)
    if not found:
        raise CalendarProblem(f"No {_server(kind)['name']} calendar can hold events.")
    address, calendar = found[0]
    uid = f"{uuid.uuid4()}@spectre-studio"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Spectre Studio//Planner//EN", "BEGIN:VEVENT", f"UID:{uid}",
             f"DTSTAMP:{_stamp(datetime.now(timezone.utc))}", f"DTSTART:{_stamp(start)}",
             f"DTEND:{_stamp(start + timedelta(minutes=minutes))}", f"SUMMARY:{_escape(title)}", "END:VEVENT",
             "END:VCALENDAR"]
    _send(kind, credentials, "PUT", urljoin(address, uid.split("@")[0] + ".ics"),
          "\r\n".join(_fold(line) for line in lines) + "\r\n",
          {"Content-Type": "text/calendar; charset=utf-8", "If-None-Match": "*"})
    return {"title": title, "calendar": calendar, "start": start.isoformat()}


def _moment(params, value):
    """A DTSTART or DTEND as a datetime (UTC if it says so) or a date, or None."""
    try:
        if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", value):
            return date(int(value[:4]), int(value[4:6]), int(value[6:8]))
        moment = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    except ValueError:
        return None
    return moment.replace(tzinfo=timezone.utc) if value.endswith("Z") else moment


def move_event(kind, href, etag, when):
    """Move one event, from Coming up, to a new start, keeping its length and everything else about it. Only if it
    is in one of the account's own calendars and hasn't changed since Coming up read it. Repeating events are
    left for the Calendar app."""
    start = _local(when)
    name = _server(kind)["name"]
    if not isinstance(href, str) or not isinstance(etag, str) or not etag or len(etag) > 200:
        raise CalendarProblem("That event isn't in the Planner's Coming up. Reload the Planner.")
    credentials = _credentials(kind)
    calendar = next((title for address, title in _calendars(kind, credentials)
                     if href.startswith(address) and re.fullmatch(r"[A-Za-z0-9_.@~-]+\.ics", href[len(address):])
                     and ".." not in href[len(address):]), None)
    if calendar is None:
        raise CalendarProblem(f"That event isn't in one of your {name} calendars, so it was left as it is.")
    data, _, current = _send(kind, credentials, "GET", href)
    if current and current != etag:
        raise CalendarProblem(f"That event changed in {name} Calendar since the Planner read it, so it was left as "
                              "it is. Reload the Planner and try again.")
    lines = _unfold(data.decode("utf-8", "replace"))
    if lines.count("BEGIN:VEVENT") != 1 or lines.count("END:VEVENT") != 1:
        raise CalendarProblem(f"This event repeats or has several parts, so move it in {name} Calendar.")
    first, last = lines.index("BEGIN:VEVENT"), lines.index("END:VEVENT")
    names = {line.split(":", 1)[0].split(";", 1)[0].upper(): number for number, line in enumerate(lines)
             if first < number < last and ":" in line}
    if {"RRULE", "RDATE", "RECURRENCE-ID"} & names.keys():
        raise CalendarProblem(f"This event repeats, so move it in {name} Calendar.")
    if "DTSTART" not in names:
        raise CalendarProblem(f"This event has no start time, so move it in {name} Calendar.")

    def read(key):
        head, value = lines[names[key]].split(":", 1)
        return _moment(head.partition(";")[2], value.strip())

    old_start, old_end = read("DTSTART"), read("DTEND") if "DTEND" in names else None
    if isinstance(old_start, date) and not isinstance(old_start, datetime):
        day = start.astimezone().date()   # a whole-day event keeps being a whole day, on the new date
        lines[names["DTSTART"]] = f"DTSTART;VALUE=DATE:{day:%Y%m%d}"
        if "DTEND" in names:
            length = (old_end - old_start) if isinstance(old_end, date) and not isinstance(old_end, datetime) else timedelta(days=1)
            lines[names["DTEND"]] = f"DTEND;VALUE=DATE:{day + length:%Y%m%d}"
    else:
        lines[names["DTSTART"]] = f"DTSTART:{_stamp(start)}"
        if "DTEND" in names:
            same_kind = isinstance(old_end, datetime) and (old_end.tzinfo is None) == (old_start.tzinfo is None)
            length = old_end - old_start if same_kind and old_end > old_start else timedelta(hours=1)
            lines[names["DTEND"]] = f"DTEND:{_stamp(start + length)}"
    if "SEQUENCE" in names:
        number = lines[names["SEQUENCE"]].split(":", 1)[1].strip()
        lines[names["SEQUENCE"]] = f"SEQUENCE:{int(number) + 1 if number.isdigit() else 1}"
    else:
        lines.insert(last, "SEQUENCE:1")
    title = next((event["title"] for event in parse_ics("\n".join(lines))), "(no title)")
    _send(kind, credentials, "PUT", href, "\r\n".join(_fold(line) for line in lines) + "\r\n",
          {"Content-Type": "text/calendar; charset=utf-8", "If-Match": etag})
    return {"title": title, "calendar": calendar, "start": start.isoformat()}
