## Story
As a member, I want to create an appointment for a contact with a start, an end and a note, so that the business has its agenda in one place.

## Acceptance criteria
- [ ] Given a member of a business and one of its contacts, when they create an appointment with a start, an end and an optional note, then it is saved for that contact and the answer shows it.
- [ ] Given a member, when the end is not after the start, or the contact belongs to another business or does not exist, then the appointment is not created and the answer says why.
- [ ] Given a contact with appointments, when a member of the business asks for them, then they get that contact's appointments ordered by start, and never those of another business.

## Plan
- A new appointments area of this backend: an appointment belongs to a business and to one contact, and has a start, an end, an optional note and who created it.
- Two actions under the contact: create an appointment and list its appointments. Any role of the business can use them.
- The contact is looked up the same way as in the rest of the contacts, so another business's contact answers "not found".
- The new actions show up in the API documentation and a short note is added to the docs.

## Out of scope
- Changing or cancelling an appointment (#2).
- The agenda by day and week and the appointments inside the contact's file (#3).
- Working hours and the length of an appointment (#4), and overlap checks (#7).
- Google Calendar and everything in `wanps-core` (#5 onwards).
- Assigning an appointment to a member, reminders and notifications.

## Decisions made
- The member sends the start and the end; the standard length comes later with #4.
- A start in the past is allowed, so the team can register an appointment that already happened.
- Overlapping appointments are allowed for now; the double-booking check is #7.

## Suggestions (your call)
- Reuse the contact lookup that the contact file already has (`ContactFileMixin`) instead of writing another one.
