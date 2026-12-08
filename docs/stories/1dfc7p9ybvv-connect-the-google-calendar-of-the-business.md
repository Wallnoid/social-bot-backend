## Story
As a business admin, I want to connect the business's Google Calendar, so that its appointments and busy times are shared with it.

## Acceptance criteria
- [ ] Given an admin of a business with no calendar, when they start the connection and grant the permissions in Google, then the business is connected and shows the email of the Google account. Connecting again replaces the previous account with the new one.
- [ ] Given an admin who is connecting, when they cancel in Google, do not accept every permission, or use an attempt that expired or belongs to another business, then nothing new is connected and they are told why.
- [ ] Given a member of the business, when they look at the calendar, then they see whether it is connected and with which account. Only an admin can connect, and the Google keys are never shown.

## Plan
- In `wanps-core`, a new app `wanps.calendar`: the Google permission flow and the saved connection with its key encrypted. It knows nothing about businesses.
- It uses `requests`, already a dependency, so nothing new is installed.
- This repo links each connection to its business, as it does with channel accounts, and serves the endpoints to start, finish and look at the connection.
- The Google client id and secret belong to the platform, one for every business, and come from `.env`.
- Tests simulate Google. At the end `wanps-core` 0.8.0 is released and this repo is pinned to it; the release is published only after an explicit yes.

## Out of scope
- Sending appointments to Google (story 6).
- Reading busy times (story 7).
- Disconnecting (story 8).
- Warning that Google revoked the access.
- Cal.com, and one calendar per team member.

## Decisions made
- The calendar used is the primary one of the connected Google account.
- Google returns to a page of the frontend, which passes the result to this backend with the admin's session.

## Suggestions (your call)
- A fake Google for development, like the fake Meta, so the frontend can be tried without credentials. Not included for now.

## Notes
- While the Google app is in "Testing", a connection expires after 7 days and only test users can connect. Publishing it (and Google's verification for the Calendar permissions) is needed for production.
