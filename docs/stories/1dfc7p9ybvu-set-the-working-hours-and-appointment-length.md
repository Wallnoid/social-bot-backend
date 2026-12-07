## Story
As a business admin, I want to set the working hours and the length of an appointment, so that only valid times can be booked.

## Acceptance criteria
- [ ] Given an admin of the business, when they save the hours of each day of the week (none, one or several ranges per day, such as 09:00–13:00 and 15:00–18:00) and the length of an appointment in minutes, then any member who reads the settings gets them back as saved.
- [ ] Given ranges that overlap or do not end after they start, a length outside 5 to 480 minutes, or a member who is not an admin, when the settings are saved, then nothing changes and the answer says why.
- [ ] Given a business that has never set them, when a member reads the settings, then they get every day without hours and no length.

## Plan
- One settings record per business, with the 7 days, their ranges in local time (`HH:MM`, in the business time zone) and the length.
- One action to read them (any member) and one to replace them all (admin only).
- The validation is all-or-nothing: if one range is wrong, nothing is saved.
- It shows up in the API documentation and the docs note is updated.

## Out of scope
- Rejecting or flagging the appointments members set up outside the hours. The hours limit the free hours (#7) and the assistant (#9, #10).
- Holidays, closed dates, breaks between appointments, a time zone per business.
- Free hours and Google Calendar (#5, #7).
- Hours per member (#13).
- Filling in the end of an appointment from the length.

## Decisions made
- Members can book outside the hours.
- A day can have several ranges.
- The settings are `GET` and `PUT /api/v1/crm/appointments/settings/`.

## Suggestions (your call)
- None.
