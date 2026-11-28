---
version: 1
slug: "src-sis-frontend"
primary_target: "src/sis/frontend"
related_targets: ["src/frontend"]
---

# Chalkmind surfaces: school console (src/sis/frontend) and parent assistant (src/frontend)

Scope: interface-only redesign and rebrand of both apps under the new Chalkmind identity ("by Aurexis"). Mode: Operate. Phone first, Arabic RTL default with English toggle. Role-based arrangement in the SIS (each role's primary screens get the bottom tab bar). Do NOT change how the assistant's answer messages render in chat (MessageContent, blocks/*, answerBlock.css): user instruction.

## Direction contract

THESIS: Chalkmind is chalk on a board: the user's own logo sets the world. It refuses gradients, glow and invented palettes (the user rejected aurora, neon, uniform navy as "AI-looking"); the screen is the dark board, the text is chalk, and one chalk-yellow idea-dot marks where you are.

OWN-WORLD: Board #151d19 owns the shell (top bar, desktop rail, phone tab bar) and the dark default ground; surfaces are one step lighter board with chalk-white 9% hairlines. Chalk #f2f0e9 for text and the primary button on dark; chalk yellow #f5c842 for the active dot, avatar, badges, focus ring and accent icons; slate #7c8a83 for secondary lines. Light theme: clean paper ground, board shell, board primary. Type: Readex Pro, lowercase "chalkmind" wordmark.

STORY: A teacher opens chalkmind on a phone and lands on their own work (timetable, attendance, marks); a parent signs in with WhatsApp and asks about their child. Both see the same mark and the same board.

FIRST VIEWPORT: Phone, RTL, dark. Board top bar: mark + "chalkmind" + school/year, then alerts, chat, avatar. Content on the board. Board tab bar with four role-chosen tabs + More sheet; the active tab carries the yellow idea-dot. Desktop: board rail on the inline-start edge with grouped screens.

FORM: User-supplied logo world (pinned by the user, overriding seed 4df8c6f0's assigned direction). Raises kept: role-chosen tabs, fixed-cell attendance marks, tabular numerals.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
