## Story
As a member, I want every appointment I create, move or cancel to show in the business's Google Calendar, so that the team sees it on their phones.

## Acceptance criteria
- [ ] Given a business with its Google Calendar connected, when a member creates an appointment, then within moments an event appears in that calendar at the same time, titled with the contact's name and with the appointment's note.
- [ ] Given an appointment already in Google Calendar, when a member moves it or edits its note, then the event changes to match; when they cancel it, the event disappears from Google Calendar.
- [ ] Given a business without a connected calendar, or Google failing, when a member creates, moves or cancels an appointment, then it is saved in Social Bot as always, without waiting for Google; when Google is back, the calendar ends up showing the latest state of the appointment.

## Plan
- The Google connector of the core learns to create, change and delete an event in the primary calendar of a connection, getting a fresh access key from the saved one.
- Each appointment remembers which Google event it is, if any.
- After saving any change, a background job sends the latest state of the appointment (create, update or delete, whichever fits), so the order of the jobs does not matter.
- If Google is down the job retries a few times; with no calendar connected it does nothing.
- Release a new version of the core and use it here.

## Decisions
- The event is titled with the contact's name and its description is the note. No phone or channel: the calendar may be shared with people outside the team.
- A cancelled appointment is deleted from Google Calendar; in Social Bot it stays, shown as cancelled.
- If another Google account is connected later, appointments already sent are created again in the new calendar the next time they change, and new ones go straight there. The old events stay in the previous calendar.
- If Google keeps failing after the retries, it is only logged; nobody sees a warning.

## Out of scope
- Sending the appointments that existed before the calendar was connected.
- Bringing changes made in Google Calendar back to Social Bot (it is one-way).
- Busy times and free hours (#7), disconnecting (#8), warning that Google revoked the access.
- Showing to members whether an appointment reached Google.

## Suggestions (your call)
- None: nothing in the code repeats yet that asks for a pattern.
