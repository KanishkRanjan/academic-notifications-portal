# Portal design rules

How every page of the portal looks. The rules follow Grauity 3.5.9 by Newton School (MIT). The values are CSS variables in `frontend/app/grauity-tokens.css`, the shared styles are in `frontend/app/globals.css`, and the shared parts are in `frontend/components/interaction.tsx`. The Grauity React package is not used.

The portal is a calm tool for reading notices and getting tasks done. It is light only, with one blue for actions and for the current place.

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
- One main (blue) button per section. In a row of cards, one per card.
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
- `PostIcon`: the icon of a post, from the 20 in `components/post-icon.tsx` (Phosphor, solid). `IconField` lets staff pick one. Menu and button icons stay Lucide.
- `Dialog`, `LoadError`, `Picker`: use these instead of new ones.
- `Steps`: previous, now and next for a week or a day.
- `stacked-table` with a `data-label` on each cell: on a phone every row becomes a title, then each label on the left with its value on the right, then its buttons.
- `moment()` in `lib/reports.ts`: every date with a time, such as "22 Dec, 14:05". `dateLabel()` in `lib/api.ts`: a date alone.

## Screen widths

Three breakpoints: 1200px (less space around the page), 900px (the menu becomes a drawer, columns stack) and 600px (phone). A part that depends on its own width uses a container query instead of a fourth breakpoint. Nothing scrolls sideways except tabs, filter buttons and wide tables, inside their own box.

## Colour

Only the variables. Brown means late or required, red means an error or something that cannot be undone, green means done. Colour never carries the meaning alone. Text has a contrast of at least 4.5:1.

## Do not

- Add a text size, weight, breakpoint or colour that is not listed here.
- Use the browser's own file button, checkbox or radio button, or a raw `toLocaleString()` date.
- Put a pale square or circle behind an icon.
- Put a small capital line above a heading, a panel inside a panel, or a coloured bar down one side of a box.
- Crowd everything to the left while the right side stays empty. Rows use the full width.
- Show code words or setting names to students. Staff get plain words first; a setting name may follow in a closed "How to" part.
