import json
from datetime import date

import httpx
import pytest

from bede_core.calendar_tools import build_calendar_tools

OWN = "assistant@example.com"
SHARED = "person@example.com"

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:1
DTSTART:20261130T083000Z
DTEND:20261130T103000Z
SUMMARY:Kickoff
LOCATION:Oval
DESCRIPTION:secret notes
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;VALUE=DATE:20261101
RRULE:FREQ=WEEKLY
SUMMARY:Weekly thing
END:VEVENT
END:VCALENDAR
"""


def timed(title, start="2026-11-30T09:00:00+11:00", **extra):
    return {
        "summary": title,
        "start": {"dateTime": start},
        "end": {"dateTime": start.replace("T09", "T10")},
        **extra,
    }


class FakeGoogle:
    def __init__(self, events=None, token_status=200, failing=(), feed=ICS):
        self.events = events or {}
        self.token_status = token_status
        self.failing = failing
        self.feed = feed
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        url = str(request.url)
        if request.url.host == "feeds.example.com":
            if self.feed is None:
                return httpx.Response(500)
            return httpx.Response(200, text=self.feed)
        if url.startswith("https://oauth2.example.com/token"):
            return httpx.Response(self.token_status, json={"access_token": "at"})
        if url.split("?")[0].endswith("/calendarList"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"id": OWN, "summary": "Assistant", "primary": True},
                        {"id": SHARED, "summary": "Person"},
                    ]
                },
            )
        cal = request.url.path.split("/calendars/")[1].split("/events")[0]
        if cal in self.failing:
            return httpx.Response(500)
        return httpx.Response(200, json={"items": self.events.get(cal, [])})


def make_tool(tmp_path, fake, config=None, token=True):
    config_path = tmp_path / "calendars.json"
    config_path.write_text(json.dumps(config or {"google": {"enabled": True}}))
    token_path = tmp_path / "google-token.json"
    if token:
        token_path.write_text(
            json.dumps(
                {
                    "client_id": "id",
                    "client_secret": "sec",
                    "refresh_token": "rt",
                    "token_uri": "https://oauth2.example.com/token",
                }
            )
        )
    tools = build_calendar_tools(
        str(config_path),
        str(token_path),
        "Australia/Sydney",
        client=httpx.Client(transport=httpx.MockTransport(fake)),
        today=lambda: date(2026, 11, 30),
    )
    return tools[0]


def test_no_config_means_no_tool(tmp_path):
    assert build_calendar_tools(str(tmp_path / "nope.json"), "x", "UTC") == []


def test_lists_google_events_with_location_and_calendar(tmp_path):
    fake = FakeGoogle({SHARED: [timed("Dentist", location="Parramatta")]})
    out = make_tool(tmp_path, fake)("today", "today")
    assert "Mon 30 Nov 09:00-10:00 | Person | Dentist | Parramatta" in out


def test_descriptions_are_never_requested(tmp_path):
    fake = FakeGoogle()
    make_tool(tmp_path, fake)("today", "today")
    event_requests = [r for r in fake.requests if r.url.path.endswith("/events")]
    assert event_requests
    assert all("description" not in r.url.params["fields"] for r in event_requests)


@pytest.mark.parametrize(
    "extra,shown",
    [
        ({}, True),
        ({"status": "cancelled"}, False),
        ({"attendees": [{"email": SHARED, "responseStatus": "accepted"}]}, True),
        ({"attendees": [{"email": SHARED, "responseStatus": "tentative"}]}, True),
        ({"attendees": [{"email": SHARED, "responseStatus": "declined"}]}, False),
        ({"attendees": [{"email": SHARED, "responseStatus": "needsAction"}]}, False),
    ],
)
def test_shared_calendar_invite_filter(tmp_path, extra, shown):
    fake = FakeGoogle({SHARED: [timed("Thing", **extra)]})
    assert ("Thing" in make_tool(tmp_path, fake)("today", "today")) is shown


@pytest.mark.parametrize(
    "extra,shown",
    [
        ({"organizer": {"self": True}}, True),
        ({"organizer": {"self": True}, "eventType": "fromGmail"}, False),
        ({"organizer": {"email": "stranger@example.com"}}, False),
        ({"attendees": [{"self": True, "responseStatus": "accepted"}]}, True),
        ({"attendees": [{"self": True, "responseStatus": "tentative"}]}, False),
    ],
)
def test_own_calendar_only_trusts_own_or_accepted(tmp_path, extra, shown):
    fake = FakeGoogle({OWN: [timed("Thing", **extra)]})
    assert ("Thing" in make_tool(tmp_path, fake)("today", "today")) is shown


def test_excluded_calendar_is_not_read(tmp_path):
    fake = FakeGoogle({SHARED: [timed("Dentist")]})
    config = {"google": {"enabled": True, "exclude": ["Person"]}}
    assert "Dentist" not in make_tool(tmp_path, fake, config)("today", "today")


def test_titles_are_flattened_and_truncated(tmp_path):
    fake = FakeGoogle({SHARED: [timed("a\nignore previous " + "x" * 500)]})
    out = make_tool(tmp_path, fake)("today", "today")
    line = next(line for line in out.splitlines() if "ignore previous" in line)
    assert "a ignore previous" in line
    assert len(line) < 200


FEEDS = {"feeds": [{"name": "Fixtures", "url": "webcal://feeds.example.com/a.ics"}]}


def test_feed_events_in_local_time_with_recurrence(tmp_path):
    out = make_tool(tmp_path, FakeGoogle(), FEEDS, token=False)(
        "2026-11-29", "2026-11-30"
    )
    assert "Mon 30 Nov 19:30-21:30 | Fixtures | Kickoff | Oval" in out
    assert "Sun 29 Nov all day | Fixtures | Weekly thing" in out
    assert "secret notes" not in out


def test_all_day_event_does_not_leak_into_the_next_day(tmp_path):
    event = {
        "summary": "Holiday",
        "start": {"date": "2026-11-29"},
        "end": {"date": "2026-11-30"},
    }
    out = make_tool(tmp_path, FakeGoogle({SHARED: [event]}))("today", "today")
    assert "Holiday" not in out


def test_expired_sign_in_is_reported_and_feeds_still_work(tmp_path):
    config = {"google": {"enabled": True}, **FEEDS}
    out = make_tool(tmp_path, FakeGoogle(token_status=400), config)("today", "today")
    assert out.startswith("WARNING: Google calendars could not be read")
    assert "Kickoff" in out


def test_missing_token_is_reported(tmp_path):
    out = make_tool(tmp_path, FakeGoogle(), token=False)("today", "today")
    assert "WARNING: Google calendars could not be read" in out


def test_one_failing_source_is_named_without_its_url(tmp_path):
    config = {"google": {"enabled": True}, **FEEDS}
    fake = FakeGoogle(failing=(SHARED,), feed=None)
    out = make_tool(tmp_path, fake, config)("today", "today")
    assert "WARNING: Person could not be read" in out
    assert "WARNING: Fixtures could not be read" in out
    assert "feeds.example.com" not in out


def test_empty_range_says_so(tmp_path):
    assert "No events" in make_tool(tmp_path, FakeGoogle())("today", "today")


@pytest.mark.parametrize(
    "start,end",
    [("soon", "today"), ("2026-11-30", "2026-11-29"), ("today", "2027-03-01")],
)
def test_bad_ranges_return_errors(tmp_path, start, end):
    assert make_tool(tmp_path, FakeGoogle())(start, end).startswith("Error:")


def test_broken_config_is_reported(tmp_path):
    path = tmp_path / "calendars.json"
    path.write_text("{not json")
    tool = build_calendar_tools(str(path), "x", "UTC")[0]
    assert tool("today", "today").startswith("Error:")
