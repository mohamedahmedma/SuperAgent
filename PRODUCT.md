# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Chalkmind has two audiences in Egyptian schools, and both use it mostly on a phone.

- **Parents and guardians** use the parent assistant (the Vue app, `src/frontend`, served on `:3000`). They sign up with the WhatsApp number the school holds for them and ask about their child: attendance, grades, timetable and school information, in Arabic or English. Typical use is short, one-handed, on a mid-range Android phone, between other things.
- **School staff** use the school console (the React app, `src/sis/frontend`, served at `:8300/ui`): teachers, floor and attendance supervisors, school managers (principals), school owners and system admins. What each person needs most depends on their role: a teacher takes attendance and enters marks from the classroom, a supervisor reviews registers, a manager oversees structure, staff and promotions.
- **School administrators** also use the `:3000` app to manage the knowledge base (documents the assistant answers from).

## Product Purpose

Chalkmind connects school and home. The school console is the school's own system of record (year levels, classes, students, guardians, attendance, marks, timetable, homework, staff roles, staff chat). The parent assistant answers a parent's questions about their own child, live from that record, through a token the chat model cannot forge. Success means a parent gets a correct answer about their child in seconds, and a teacher finishes attendance or marks from a phone without needing a laptop.

## Positioning

A school record and a parent assistant built as one family: the parent's answer is read live from the same register the teacher just filled in, and the parent can only see what the school says they are allowed to see.

## Operating Context

- Phone first: most, if not all, use is on a phone. Desktop must still work for registrars and managers doing bulk work (imports, structure, roles).
- Arabic is the default language, laid out right to left, with an English toggle. Data is bilingual (Arabic and Language sections, Arabic names).
- Role-scoped: every SIS screen is gated by permissions, and the most important screens differ per role (teacher → timetable, attendance, marks, homework; attendance supervisor → attendance; manager/owner → school overview).
- Schools may run offline or behind filters: the SIS bundles every asset and fetches nothing from a CDN at runtime.
- Parents register and sign in with WhatsApp; staff sign in with a username and password.

## Capabilities and Constraints

- This round of work is interface-only: layout, visual identity, arrangement and responsive behaviour. No API, route or behaviour changes.
- SIS stack: React 18 + Vite + Bootstrap 5, hash router, i18n via `src/sis/frontend/src/locale/ar.js`, built into `src/sis/web` and served by the Python service.
- Parent assistant stack: Vue 3 + Pinia + Vite, served by nginx in Docker.
- Both run locally through `docker compose` (`superagent-sis`, `superagent-frontend`).

## Brand Commitments

- Product name: **Chalkmind** (wordmark lowercase: "chalkmind"), confirmed by the user. A product of Aurexis with its own identity; every footer reads **"Powered by AUREXIS"** (user's wording, kept in English in both languages).
- Logo: supplied by the user (2026-11-09): a stick of chalk whose tip opens into a small network of ideas (two chalk-yellow nodes, one ring node, a slate line), chalk-white wordmark on a dark green-black board. Recreated as SVG at `src/sis/frontend/public/brand/chalkmind-mark.svg` and in `src/frontend/src/components/BrandLogo.vue`.
- Colours come from the logo only: board #151d19 (shell and dark ground), chalk #f2f0e9 (text, primary button on dark), chalk yellow #f5c842 (the one accent, the "you are here" dot), slate #7c8a83. Dark is the default theme. The user rejected pastel/aurora gradients, neon glows, navy "uniform" and other invented palettes as looking AI-made; do not reintroduce gradients or glow palettes.
- The two apps are one family: the school console and the parent assistant share the identity.
- Do not change how the assistant's answer messages render in the parent chat (MessageContent, answer blocks).

## Evidence on Hand

- Demo school data (fictional): "Nile Modern School", 418 students, 30 classes, Arabic and Language sections (`src/sis/demo`).
- No testimonials, customer logos, metrics or pricing exist; none may be invented.

## Product Principles

1. The phone is the primary device; desktop is the extension.
2. Show each person the work their role does first; never show doors that are closed to them.
3. Arabic first, right to left, without breaking English.
4. One family: school and home should feel like two sides of the same notebook.
5. Calm and trustworthy over flashy: this is about people's children.

## Accessibility & Inclusion

- Large touch targets (≥ 44px) and legible Arabic type on small screens.
- Usable by parents with modest digital literacy; plain language in both Arabic and English.
- Respect reduced motion; meet WCAG AA contrast in light and dark.
