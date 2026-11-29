# Calendar tool

## Goal

Make the morning briefing useful by letting Bede read calendars, without giving
it access to the user's own account or any ability to change events.

## Access model

- Bede signs in as a **dedicated assistant Google account**. People share
  calendars to it with "See all event details".
- OAuth scope is `calendar.readonly` only. No mail, no Drive, no writes.
- No private ("secret address") iCal links are passed around. Plain `.ics`
  feeds are used only for public subscriptions.
- Sign-in is a one-off script (`scripts/google-calendar-signin.py`) run on the
  user's machine. It reuses a Web OAuth client; the user pastes back the
  redirected address, so nothing has to listen on the redirect host. The Google
  app must be "In production" or the refresh token expires after 7 days.
- The token and config are mounted read-only at `/calendar`, outside the vault,
  so vault tools cannot read them.

Event titles, times and locations are sent to the model and to Telegram. The
user has approved this.

## Tool

`get_events(start_date, end_date)` in `bede-core`, dates `YYYY-MM-DD` or
`today`, inclusive, at most 31 days. Returns one line per event: date, time,
calendar name, title, location, in the configured timezone. It is registered
only when `/calendar/calendars.json` exists:

```json
{
  "google": {"enabled": true, "exclude": ["calendar name"]},
  "feeds": [{"name": "Fixtures", "url": "https://example.com/x.ics"}]
}
```

All calendars visible to the assistant account are read unless excluded, so a
newly shared calendar needs no configuration.

## Rules

- Event descriptions are never requested or shown.
- Cancelled events are skipped.
- Skipped: events the calendar's owner has declined or not yet answered.
- On the assistant account's own calendar, which strangers' invites and
  forwarded mail can reach, only events it organised or accepted are shown, and
  events Google created from mail are skipped.
- Titles and locations are flattened to one line and truncated.
- A source that cannot be read is reported at the top of the result, so a
  failure never looks like an empty day. Errors never include URLs or tokens.

## Scheduled runs are read-only

Event text is untrusted input, so scheduled runs do not get `write_file` or
`commit_and_push`. This is enforced in code, not by the prompt. Free-text chat
keeps them. A future task that must write (an evening journal) needs an explicit
opt-in.

MCP toolsets are not filtered by this; none are deployed. Revisit before
deploying one.

## Not included

Creating or editing events, reading mail, per-task write opt-in.
