# Portal design rules

How every page of the portal looks. The rules follow Grauity 3.5.9 by Newton School (MIT). The values are CSS variables in `frontend/app/grauity-tokens.css`, the shared styles are in `frontend/app/globals.css`, and the shared parts are in `frontend/components/interaction.tsx`. The Grauity React package is not used.

The portal is a calm tool for reading notices and getting tasks done. It is light only, with one blue for actions and for the current place.

## What the owner likes

Every new or changed page follows these. They come from the pages the owner chose: Announcements, Subject updates, Policies, Preferences and the signed-out pages.

1. **Easy on the eye.** A student sees what matters in one look down the page. What needs them comes first, then everything else.
2. **Even.** Things of one kind start and end on the same line. Dates and states end on the right edge, so the eye runs down one side.
3. **Roomy.** Space is used on both sides. A phone page is never crowded: it shows less, not smaller, and a page that gathers things from other pages fits one screen.
4. **Simple.** Plain rows and thin lines before boxes. A box is for something that needs an answer.
5. **Useful.** A button, icon or number that adds nothing is removed. Nothing is shown twice.
6. **Its own look.** The portal's drawings and solid icons, never the usual look of a generated page: no gradients, glows, pale circles behind icons or decoration without a purpose.
7. **Clear words.** A name says what to do ("Needs your response", not "To do"). A number says what it counts ("5 updates, soonest deadline first", never a lone 5).

## How a page is built

A page that lists things has these parts, in this order. `/announcements` and `/subject-updates` are the examples to copy.

1. **Title row.** `PageHeading`, with search, filters and sort beside it. They move under the title before they squeeze it. On a phone, search and filters are icons beside the title.
2. **What needs the reader.** The item with the soonest deadline is a coloured area with a drawing, its name, its deadline and one button. Up to two more are plain rows below it, under **Then these**, with **See all 7** when there are more. On a wide screen the area is one low band, so that a single item does not fill the page. On a phone it reaches both edges and the button goes below. Nothing waiting means no area.
3. **The full list.** A heading, then a button for each kind or subject. Many choices, or a visitor who has none of their own, get a dropdown.
4. **Rows by day.** The icon on the left, then the title and one line of text (two on a phone), and the date or state on the right. The whole row opens the item.

**See all** opens the same page with only those items: a link back, the title, how many there are, and plain rows.

**Moving between pages** feels immediate. A page that was open before shows what it had at once and updates quietly, and **Loading…** is only for the first visit.

Other patterns:

- **A student's overview:** `/` greets the student, with the date below. A laptop has two columns without boxes: what needs a response and what is new on the left; today, with the next place to be as a coloured block, and what is coming up on the right. A phone has no lists. It shows four things on one screen: the next place to be as a coloured band that reaches both edges, then one line with a small drawing for the next exam, for what needs a response and for the inbox. Each line opens its page. A post that needs a response is not listed again as new.
- **Categories to browse:** the Policies page puts pending responses first. On a laptop, illustrated topics sit beside the selected policy list. On a phone, the directory shows short topic descriptions, and each topic opens its own list under an illustrated heading. The signed-out overview uses illustrated tiles that link to those topics.
- **Forms:** `/forms` is built from the parts of the Announcements page and looks the same: search, filters and sort, what needs a response, then every form under the day it was posted, with buttons for **Pending**, **Submitted** and **Closed**. The owner found **To fill in** naive as a name: a filter is named by the state of its items, in one word. The owner turned down two other layouts, because each page having its own style makes the portal feel like several products. A new list starts from these parts (`Waiting`, `KindButtons`, `DayList`, `ListRow`, `UpdateFilters`), not from a new layout.
- **Filling in a form:** its own page, built like one post. What it is for and the questions are on the left. How many are answered, the due date and **Send form** stay beside them, or at the bottom of a phone. Up to six choices are buttons, more are a dropdown. Only questions that can be skipped say so (**Optional**), without red stars. Pressing **Send form** too early marks the empty questions and goes to the first. Answers stay on the device until they are sent. After sending, the page shows the answers, and **Change my answers** if the form allows it.
- **Polls:** `/polls` shows the poll that closes first, then every other open one, then what is over. Each open poll in the list has its own **Vote** button, so that it is clear that all of them can be opened, in any order. A poll opens on its own page, built like the page of one post: the choices, and beside them (at the bottom of a phone) what is chosen and the button. After voting, the results take the place of the choices, and **Next poll** leads on.
- **Meetings:** `/meetings` starts with the next meeting and how far away it is. The others follow by date, each with a calendar leaf on the left and the time on the right. What is rarely needed, such as earlier meetings and the Google account, is one line at the bottom that opens. Each meeting has its own page with the button to join; staff find attendance and the link there, not in the list. Creating one asks for four things. More choices show only when the students do not fit in one call, already filled in, with the calls listed by time below them. A divided meeting is one entry in the list, and its page has the same list by time with **Join** beside each call and the current one in pale blue. No teacher is attached to a call.
- **Notifications:** `/inbox` groups notices by day, newest first. Unread titles are bold with a blue dot. Selecting a notice opens it. Laptop uses F2 rows with the notice type and short description on one line beneath the title, plus H2 day headings followed by a thin divider. Phone uses D2 with the same date labels and thin dividers as laptop, and omits descriptions from the list. Each row shows its time and any response deadline. The page shows the unread count and offers **Mark all as read** when there are unread notices.
- **A week of classes:** `/class-card` is a calendar that works like Google Calendar. The timeline is always 08:00 to 20:00 with hours of the same height, and only a class outside those hours makes it longer. Every class is exactly as long as it lasts, in the colour of its subject; exams are yellow and the class that is on now is solid blue. Day columns have the same width. Classes that clash share the column: beside each other, or the later one over the earlier one where that is too narrow. An orange line marks the time now. Pressing a class shows all its details. On a holiday the whole day is one pale orange area with the palm drawing, the holiday’s name and **No classes**. A phone shows one day, with a button for each day of the week above it.
- **One post:** `PostPage`, for every kind of post. On a wide screen the text is on the left, with the answer and then the details on the right, in view while the page scrolls. A phone starts with a coloured band that reaches both edges: the colour and drawing of the policy's category or of the post's icon. The title has the whole width and the drawing stands beside the details. What the student has to do stays in a bar at the bottom of the screen. The link back names the page it returns to.
- **Workspace:** its lists look like Announcements, without buttons in the rows. A row opens the post as students see it, with what staff can do beside it: the most likely button in blue, one other below it, and what deletes or hides as a small red link after the details. On a phone both buttons stay at the bottom, the blue one on the right. What is taken down stays at the end of the list in grey.
- **Something that is called off:** in its list, the row turns grey with a red **Cancelled** where the time was. On its page the time is struck through and a pale red box gives the reason. It is never the first item of a page, and it goes when its day is over. See `/meetings`.
- **Emails:** plain text and very few words, without a logo, colours, pictures or buttons: one line, the deadline, one address. The owner refused designed emails. See `backend/portal/emails.py`.
- **Settings:** one row per setting with one clear choice. What cannot be changed goes in a note, not in a locked control. See `/preferences`.
- **Moving around on a phone:** a bar at the bottom has the four pages used most and **More**, which opens the rest as a list that comes up from the bottom. The top bar has only the school's mark, the name and the bell. The bar goes on the page of one post, where the answer needs that place.
- **No connection:** the page stays as it was, with one grey line under the top bar: **No connection**, and when it was updated. Never a red error, and never another page instead. What is not on the device shows a drawing, one sentence and no button, because it opens by itself. A button that sends something is off and says **Reconnect to reply**.
- **A newer version:** the open portal moves to it by itself, without a message or a button, when somebody comes back to it or opens the next page. Never while something is typed or a window is open.
- **Saved, but not read again:** the page says **That worked**, that it may show old records, and offers **Try again**. It never says this after a save that failed, and never shows old text as if it was just saved.
- **Leaving with typed work:** the page asks once, and only when somebody really leaves: not for a move inside the page or for what is open already. Whoever stays keeps everything that was typed.
- **Notifications on this device:** one row in Preferences, **On** or **Off**, that looks like every other row and shows on every phone and computer whose browser can do it. Never call it a phone: Campus can be installed on a computer too. **On** and **Off** are small and stay beside the name on a phone too, as on a laptop. Choices with longer words go below the name, across the full width. No description, drawing, button or extra tick boxes: whatever reaches the inbox reaches the device. The owner found a version with more choices ruined the page. Keep a settings page to one plain list, and do not add a second choice where an existing one can decide.
- **Installing:** a blue band with its drawing in Preferences and a line in the menu, both **Install Campus**, on a phone or computer that can install the app and does not have it. Nothing pops up by itself.
- **What happens today:** in a list by date, today's row is a pale blue band with square corners that reaches both edges of the page, with slightly larger text and **Today** or **Going on now** in brown. The row keeps its place and its columns, and goes when it is over. See `/examinations`.
- **Few items:** a page that rarely holds more than a handful of posts has no search, filters or day headings, and its rows end with the date.
- **Sign in needed:** a drawing, what the page is for, and **Sign in**. See `components/signed-out.tsx`.
- **Drawings:** a flat coloured shape behind black outlines, through `Drawing`. Each topic has its own drawing and colour, and never a flat icon on a coloured patch. Decoration only, so screen readers skip them.

## How a new design is chosen

1. Look at the real page first, on a phone and a laptop, and say what is wrong with it.
2. Show two or three different designs before building a new look. Write the name on every picture, such as "Laptop 2" or "Phone B".
3. Design the phone and the laptop each for itself. A phone page is not a squeezed laptop page.
4. Show the hard cases: many items, none, long names, and no deadline.
5. Build the chosen design in the real page and send pictures of it. Open a pull request only after the owner says yes.
6. Check at 320, 390, 640, 860 and 1440 px, as a visitor, a student and staff where the page differs. Look for sideways scrolling, split words, uneven edges and cards that do not line up.

A preference the owner states during that work is added here.

For the Policies redesign, the owner chose C1 on laptops (illustrated topics beside the selected policies) and C3 on phones with short descriptions under the topic names. Opening a topic on a phone shows its drawing and description in a coloured band above the policies.

For the Inbox, the owner wants every notice closed when the laptop page opens. The shaded **Today** heading works on phones but feels out of place on laptops. The owner found the repeated drawings excessive.

The owner picked Phone D, with the notice title first and its type and deadline underneath. Laptop D felt too compact and the owner also declined Laptop E with dates in the margin.

The owner liked Laptop G with short descriptions and shaded unread rows and asked to compare more title-first versions of Laptop F.

## The staff guide

`docs/staff-guide/Campus staff guide.pdf` tells staff which buttons to press. Changing a staff screen also means changing `docs/staff-guide/guide.html`:

- `scripts/staff-guide portal` runs the demo, `scripts/staff-guide pictures` takes the pictures from it and `scripts/staff-guide` makes the PDF. It stops when a name in `<b>` is on no screen or a permission is missing.
- Plain words, short numbered steps, one picture for each main screen, few lines and much empty space. Only invented people.
- When a step is hard to explain, tell the owner and do not write around it.

## Text

Mona Sans. Six sizes, always through the variables:

| Size | For                                                                   |
| ---- | --------------------------------------------------------------------- |
| 28px | The page title, once per page                                         |
| 20px | Section headings, and the figures in reports                          |
| 18px | Titles of cards and overview panels                                   |
| 16px | Titles in lists, posts, messages, and what people type on a phone     |
| 14px | Buttons, fields, tables, details, help                                |
| 12px | Badges, table headings, counts and menu group names. Never a sentence |

A phone uses the same sizes as a laptop. The steps between a page title, a heading, a post's title and its details stay easy to see.

Three weights: 400 for text, 550 for buttons, labels and links, 650 for headings and names.

A page title is the page's name in the menu, and the overview greets the person instead. No slogans, and no small line above a title.

## Space

4, 8, 12, 16, 24, 32 and 48px. A label is closer to its own field than to the field above. Things that belong together are closer than things that do not. The last thing in a panel adds no space of its own.

## Controls

- Buttons, fields, dropdowns and pickers are 40px high, and 44px on phones. Controls in one row have the same height.
- Words never split inside a button, tab, badge or table heading. Use `overflow-wrap: anywhere` only for text that people or files supply, such as names, links and addresses.
- What staff can correct has one plain button in the box beside the page, such as **Change meeting**. What cannot be undone is a red text link below the details, and its window asks for a reason or says what is lost. On a phone both follow the text.
- One main (blue) button per section. In a row of cards, one per card.
- A list that grows with the college shows 50 rows, then **Show 50 more of 763**. Search and filters look through all of them, and going back returns to the same place. Use `usePage` in `components/interaction.tsx`.
- In a list, what a row is stands on the left and its buttons on the far right. The buttons go below only when the name has too little room.
- A result such as "14 students" goes in the summary above a button, not beside the button.
- A setting that cannot be changed is shown ticked and disabled, with the reason beside it.
- A form asks only for what the chosen option needs, and lists only choices that can be saved.
- Cards or buttons in one group are the same size, whatever they hold. On a phone they share the width, and one left alone on a line fills it.
- Checkboxes and radio buttons are Grauity's, 20px and drawn in `globals.css` on the browser's own inputs. Write a plain `<input type="checkbox">` inside a `label`; give it no style of its own. Choices that belong to another choice are indented under its words. A setting that turns on or off alone is a switch (`className="switch"`).
- Corners are 4px for badges, 8px for controls and 12px for panels and dialogs.

## Shared parts

- `PageHeading`: the title, one line of help and the page's actions. On phones the actions go below.
- `SectionTabs`: one row that scrolls sideways and fades where more follows. Tabs inside a tab are filled instead of underlined.
- `FileField`: every place that takes a file. It is the browser's own input underneath, so required, keyboard use and dropping a file work.
- `PostIcon`: the icon of a post or form, from the 20 in `components/post-icon.tsx` (Phosphor, solid). `IconField` lets staff pick one. Menu and button icons stay Lucide.
- `PostPage` and `Checklist`: one post, and what it asks of the reader. `staff` adds what Workspace needs.
- `Dialog`, `LoadError`, `Picker`: use these instead of new ones. `Dialog` with `sheet` comes up from the bottom of a phone. `LoadError` also knows what to show without a connection.
- `FormDialog`: a window with a few fields. Its buttons are **Go back** and the action, on the right; removing the thing is a red text button on the left. A line above the buttons says who gets a message, when somebody does.
- `NeedsResponse` and `AnnouncementRow`: what waits for the reader, and one row of a list by day. `FirstItem` and `PlainRow` are the coloured area and the rows, for any page. Give a row an `action` when several things can be started.
- `PostArt`: the drawing and colour that go with each of the 20 icons. A new icon needs both.
- `PageDrawing`: the drawing that stands for a page, such as Forms. `ClassArt` and `ExamArt` are the timetable in blue and the exam paper in yellow, for a class and an exam.
- `Steps`: previous, now and next for a week or a day.
- `stacked-table` with a `data-label` on each cell: on a phone every row becomes a title, then each label on the left with its value on the right, then its buttons.
- `moment()` in `lib/reports.ts`: every date with a time, such as "22 Dec, 14:05". `dateLabel()` in `lib/api.ts`: a date alone.

## Screen widths

Three breakpoints: 1200px (less space around the page), 900px (the menu becomes a drawer, columns stack) and 600px (phone, with the bar at the bottom). A part that depends on its own width uses a container query instead of a fourth breakpoint. Nothing scrolls sideways except tabs, filter buttons and wide tables, inside their own box.

## Colour

Only the variables. Brown means late or required, red means an error or something that cannot be undone, green means done. Colour never carries the meaning alone. On the page of one post, a pale blue box means the reader still has something to do. Once it is answered, or when it is not theirs to answer, the box is white with a thin grey line, and its buttons are blue links. Text has a contrast of at least 4.5:1.

## Do not

- Add a text size, weight, breakpoint or colour that is not listed here.
- Use the browser's own file button, checkbox or radio button, or a raw `toLocaleString()` date.
- Round the corners of something that touches the edges of the screen. Only a list that comes up from the bottom has 12px corners at its top.
- Put a pale square or circle behind an icon.
- Put a small capital line above a heading, a panel inside a panel, or a coloured bar down one side of a box.
- Crowd everything to the left while the right side stays empty. Rows use the full width.
- Put a date next to another date or name in the middle of a row, where it starts in a different place each time.
- Hide things in cards to swipe on a phone, or leave one card alone on a line with an empty space beside it.
- Let a title, name or word break into pieces to make room for a control.
- Show code words or setting names to students. Staff get plain words first; a setting name may follow in a closed "How to" part.
