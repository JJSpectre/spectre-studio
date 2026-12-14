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
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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


def _zone(params):
    """The time zone a TZID names, or None (then the time is this PC's)."""
    found = re.search(r'TZID="?([^;:"]+)', params, re.I)
    if not found:
        return None
    try:
        return ZoneInfo(found.group(1).strip())
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def _read_time(params, value):
    """(a date, or a datetime with its zone, whether it's a whole day), or None if it can't be read."""
    moment = _moment(params, value)
    if moment is None:
        return None
    if not isinstance(moment, datetime):
        return moment, True
    if moment.tzinfo is None:
        zone = _zone(params)
        moment = moment.replace(tzinfo=zone) if zone else moment.astimezone()
    return moment, False


def _iso(moment, all_day):
    return moment.isoformat() if all_day else moment.astimezone(timezone.utc).isoformat()


def parse_ics(text, keep_rules=False):
    """The VEVENTs in iCalendar text: uid, title, start, end (UTC, or a date for a whole day), all_day, where.
    Damaged events are skipped. With keep_rules, also what step 6 needs to work out repeats (see expand)."""
    events, current = [], None
    for line in _unfold(text if isinstance(text, str) else ""):
        if line == "BEGIN:VEVENT":
            current = {"exdates": []}
            continue
        if line == "END:VEVENT":
            if current is not None and current.get("start"):
                (start, all_day), finish = current["start"], (current.get("end") or current["start"])[0]
                if isinstance(finish, datetime) == all_day:
                    finish = start   # an end that doesn't match the start's kind is ignored
                event = {"uid": current.get("uid", ""), "title": current.get("title", "(no title)"),
                         "start": _iso(start, all_day), "end": _iso(finish, all_day), "all_day": all_day,
                         "where": current.get("where", "")}
                if keep_rules:
                    event.update({"begin": start, "finish": finish, "rrule": current.get("rrule", ""),
                                  "exdates": current["exdates"], "recurrence_id": current.get("recurrence_id")})
                events.append(event)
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
            moment = _read_time(params, value.strip())
            if moment:
                current["start" if name == "DTSTART" else "end"] = moment
        elif name == "RRULE":
            current["rrule"] = value.strip()[:300]
        elif name == "EXDATE":
            current["exdates"] += [moment[0] for part in value.split(",")[:500]
                                   if (moment := _read_time(params, part.strip()))]
        elif name == "RECURRENCE-ID":
            moment = _read_time(params, value.strip())
            if moment:
                current["recurrence_id"] = moment[0]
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
    return sorted(events, key=_order)[:MAX_EVENTS]


def _order(event):
    # A whole day starts at midnight on this PC.
    parsed = datetime.fromisoformat(event["start"])
    return parsed if parsed.tzinfo else parsed.astimezone()


# ---- Step 6: repeating events from a calendar file, worked out for the window Coming up shows. ----

WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
MAX_STEPS = 3000   # dates looked at per repeating event, so a damaged rule can't run away


def _key(moment):
    return moment.astimezone(timezone.utc) if isinstance(moment, datetime) else moment


def _after(moment, limit):
    """Whether moment comes after limit, where either may be a date or a datetime."""
    if isinstance(moment, datetime) and not isinstance(limit, datetime):
        return moment.astimezone().date() > limit
    if not isinstance(moment, datetime) and isinstance(limit, datetime):
        return moment > limit.astimezone().date()
    return moment > limit


def _months(moment, months):
    """The same day and time `months` later, or None when that month has no such day."""
    total = moment.month - 1 + months
    try:
        return moment.replace(year=moment.year + total // 12, month=total % 12 + 1)
    except ValueError:
        return None


def _occurrences(event, start, end):
    """The starts of a repeating event, oldest first, up to `end`. Rules it doesn't know give just the first."""
    rule = dict(part.split("=", 1) for part in event["rrule"].upper().split(";") if "=" in part)
    begin, all_day, freq = event["begin"], event["all_day"], rule.get("FREQ")
    known = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "WKST"} | ({"BYDAY"} if freq == "WEEKLY" else set())
    days = [WEEKDAYS.index(day) for day in rule.get("BYDAY", "").split(",") if day in WEEKDAYS]
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") or not set(rule) <= known or (rule.get("BYDAY") and not days):
        yield begin
        return
    interval = int(rule["INTERVAL"]) if rule.get("INTERVAL", "").isdigit() and int(rule["INTERVAL"]) > 0 else 1
    count = int(rule["COUNT"]) if rule.get("COUNT", "").isdigit() else None
    until = _read_time("", rule["UNTIL"])[0] if rule.get("UNTIL") and _read_time("", rule["UNTIL"]) else None
    zone = None if all_day else begin.tzinfo
    wall = begin if all_day else begin.replace(tzinfo=None)   # repeats keep the time on the clock, across DST
    first = 0
    if count is None and freq in ("DAILY", "WEEKLY"):
        # Skip ahead to just before the window, so a rule that began long ago doesn't use up its steps.
        period = timedelta(days=interval * (7 if freq == "WEEKLY" else 1))
        first = max(0, (_key(start) - _key(begin if not all_day else datetime.combine(begin, datetime.min.time(),
                                                                                       timezone.utc))) // period - 1)
    made = 0
    week = wall - timedelta(days=wall.weekday())
    for step in range(first, first + MAX_STEPS):
        if freq == "DAILY":
            batch = [wall + timedelta(days=step * interval)]
        elif freq == "WEEKLY":
            batch = [week + timedelta(days=step * interval * 7 + day) for day in sorted(days or [wall.weekday()])]
        elif freq == "MONTHLY":
            batch = [_months(wall, step * interval)]
        else:
            batch = [_months(wall, step * interval * 12)]
        for candidate in batch:
            if candidate is None or candidate < wall:
                continue
            moment = candidate if all_day else candidate.replace(tzinfo=zone)
            if (until is not None and _after(moment, until)) or (count is not None and made >= count):
                return
            made += 1
            if _after(moment, end if not all_day else end.astimezone().date()):
                return
            yield moment


def _in_window(begin, finish, all_day, start, end):
    if all_day:
        finish = finish if finish > begin else begin + timedelta(days=1)
        return begin <= end.astimezone().date() and finish > start.astimezone().date()
    return (finish if finish > begin else begin) > start and begin < end


def expand(events, start, end):
    """Events from parse_ics(keep_rules=True) that fall between start and end, repeats worked out: skipped dates
    (EXDATE) left out, and a changed date (RECURRENCE-ID) shown as changed instead of as the rule says."""
    changed = {(event["uid"], _key(event["recurrence_id"])) for event in events if event.get("recurrence_id")}
    found = []
    for event in events:
        all_day = event["all_day"]
        if event.get("recurrence_id") is not None or not event.get("rrule"):
            moments = [(event["begin"], event["finish"])]
        else:
            length, skipped = event["finish"] - event["begin"], {_key(moment) for moment in event["exdates"]}
            moments = [(moment, moment + length) for moment in _occurrences(event, start, end)
                       if _key(moment) not in skipped and (event["uid"], _key(moment)) not in changed]
        for begin, finish in moments:
            if _in_window(begin, finish, all_day, start, end):
                found.append({"uid": event["uid"], "title": event["title"], "start": _iso(begin, all_day),
                              "end": _iso(finish, all_day), "all_day": all_day, "where": event["where"]})
    return found


# ---- Step 6: Google Calendar, read-only, from its secret iCal address. ----

FEEDS = {"google": {"name": "Google Calendar", "account": "Google",
                    "address": re.compile(r"https://calendar\.google\.com/calendar/ical/[^/?#\s]+/"
                                          r"private-[0-9a-f]{16,64}/basic\.ics")}}
FEED_BYTES = 10_000_000


def _feed_target(kind):
    return f"Spectre Studio/calendar/{kind}"


def _feed(kind):
    if kind not in FEEDS:
        raise CalendarProblem("Choose a calendar to add.")
    return FEEDS[kind]


def feeds():
    """Each calendar that can be added by its secret address, and whether it is. Never the address."""
    return [{"kind": kind, "name": feed["name"], "connected": mail.VAULT.load(_feed_target(kind)) is not None}
            for kind, feed in FEEDS.items()]


def _read_feed(kind, url):
    name = _feed(kind)["name"]
    try:
        with _OPENER.open(Request(url, method="GET"), timeout=30) as answer:
            data = answer.read(FEED_BYTES + 1)
    except HTTPError as error:
        if error.code in (401, 403, 404, 410):
            raise CalendarProblem(f"{name} doesn't know that secret address any more. It may have been reset: copy "
                                  "it again from the calendar's settings.") from None
        raise CalendarProblem(f"{name} answered with an error ({error.code}). Try again later.") from None
    except (URLError, OSError):
        raise CalendarProblem(f"Couldn't reach {name}. Check the internet connection.") from None
    if len(data) > FEED_BYTES:
        raise CalendarProblem(f"{name} sent more than Spectre Studio reads at once.")
    text = data.decode("utf-8", "replace")
    if "BEGIN:VCALENDAR" not in text[:2000]:
        raise CalendarProblem("That address isn't a calendar. Copy the Secret address in iCal format from the "
                              "calendar's settings.")
    return text


def connect_feed(kind, url):
    """Check the secret address by reading it once, then keep it in the vault (anyone with it can read the
    calendar, so it's never written to a file)."""
    feed = _feed(kind)
    if not isinstance(url, str) or not feed["address"].fullmatch(url.strip()):
        raise CalendarProblem(f"Paste the Secret address in iCal format from {feed['name']}: Settings › your "
                              "calendar › Integrate calendar.")
    url = url.strip()
    _read_feed(kind, url)
    mail.VAULT.save(_feed_target(kind), "secret address", url)
    return feeds()


def disconnect_feed(kind):
    _feed(kind)
    mail.VAULT.delete(_feed_target(kind))
    return feeds()


def upcoming(now=None, days=DAYS):
    """Coming up from every connected calendar: iCloud (with the mail sign-in) and each secret address. A problem
    with one is reported without hiding the others."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    end = now + timedelta(days=days)
    events, sources, problems = [], [], []
    if "icloud" in mail._saved() and mail.VAULT.load(mail._target("icloud")) is not None:
        sources.append("icloud")
        try:
            events += coming_up("icloud", now=now, days=days)
        except CalendarProblem as error:
            problems.append(str(error))
    for kind, feed in FEEDS.items():
        saved = mail.VAULT.load(_feed_target(kind))
        if saved is None:
            continue
        sources.append(kind)
        try:
            text = _read_feed(kind, saved[1])
        except CalendarProblem as error:
            problems.append(f"{feed['name']}: {error}")
            continue
        named = next((line.split(":", 1)[1] for line in _unfold(text) if line.upper().startswith("X-WR-CALNAME:")), "")
        title = " ".join(_unescape(named).split())[:80] or feed["name"]
        for event in expand(parse_ics(text, keep_rules=True), now, end):
            events.append({"title": event["title"], "start": event["start"], "end": event["end"],
                           "all_day": event["all_day"], "where": event["where"], "calendar": title,
                           "account": feed["account"], "href": "", "etag": ""})
    return {"events": sorted(events, key=_order)[:MAX_EVENTS], "sources": sources, "problems": problems}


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
