## Story
As a member, I want to see only the free hours when I pick a time, so that I never double book.

## Acceptance criteria
- [ ] Given a business with its working hours and appointment length set, when a member asks for the free hours of a range of dates, then they get the slots of one appointment length that fall inside the working hours. Past slots, and slots that overlap an active appointment of Social Bot, are left out; cancelled appointments do not count.
- [ ] Given a business with its Google Calendar connected, when a member asks for the free hours, then the slots where Google says it is busy are also left out, including events that did not come from Social Bot, such as a meeting added by hand.
- [ ] Given a business without a connected calendar, or with Google not answering, when a member asks for the free hours, then they still get an answer, worked out only from the appointments of Social Bot. If Google failed, the answer says so, so the screen can warn.

## Plan
- The Google connector of the core learns to read the busy times of the calendar of a connection in a range. It is a new version of the core (0.10.0).
- A read endpoint, open to any member, takes a range of dates with the same limit as the agenda (31 days) and gives the free slots with their start and end.
- Each day is cut into slots from its working hours, in the time zone of the business. Past slots, and those that overlap an active appointment or a busy time of Google, are dropped.
- With no calendar, or with Google failing, it is worked out without Google, and the answer says when it was because of a failure.
- The working hours still do not limit what a member can book: this story only informs.

## Decisions
- The slots start at the start of each working range and go one appointment length at a time (09:00 to 13:00 with 45-minute appointments gives 09:00, 09:45, 10:30, 11:15), not a fixed grid.
- If Google fails the answer is still given, from the appointments of Social Bot only, and it is marked as not checked against Google.

## Out of scope
- The assistant offering these hours in the chat (#9), booking from there (#10), and Cal.com (#12).
- Stopping a member from booking at a busy time.
- Calendars per person (#13).

## Suggestions (your call)
- None: nothing in the code repeats yet that asks for a pattern.
