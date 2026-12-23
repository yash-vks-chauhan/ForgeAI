# ForgeAI monochrome UI

The landing page pairs a two-tone headline and rounded actions with a sample agent. At narrow widths, the sample follows the actions. **Build an agent** opens sign-in. **Try an example** focuses the question control. Changing the question updates the answer and its evidence together. The workspace uses the same controls, typography and spacing.

The builder puts the brief, source documents and build action in one column. The brief and its example shortcuts share a rounded input group. The source tray uses an original folded-document icon and a quiet dot grid. Each selected file shows its type and has a labeled removal action. In Test chat, messages scroll above a separate composer. Show up to three verified topics above an empty composer or below the most recent answer. A topic drafts its full question for editing. An underlined phrase previews a related question and sends it only on confirmation. Keep both out of the way while someone writes a draft. Opening a chat or sending a message moves to its latest reply. Answers display the ForgeAI mark and place expandable citations directly below the reply.

The workspace opens in dark mode. The topbar, sidebar and chat share the same background. A panel icon anchors the top-left corner in both desktop states. Closing the sidebar moves the wordmark out of view and widens the chat while preserving its draft. At narrow widths, the same icon opens the sidebar as a drawer. Honour reduced motion for both the icon and the panel.

The agent name, version and agent actions sit above a single row for Test chat, Sources and Build results. An underline marks the active tab. Keep the full tab labels on phones. Center Sources and Build results within the available workspace at a maximum width of 970px, with 16px margins on phones. Keep drafts in Test chat when people switch views.

A single New chat action starts a conversation with the current agent. Its adjacent menu lets users pick a different agent, while New agent sits next to the Agents heading. Sign in sits at the bottom of the sidebar on desktop and mobile. The sign-in sheet uses a single Google action and the ForgeAI mark over Vue Bits Threads. Google verifies the account and ForgeAI opens its private browser workspace. The sheet shows progress while that request runs and confirms the new session before closing. The landing CTA takes signed-in users into the builder. [Google Identity branding](https://developers.google.com/identity/branding-guidelines)

The upload panel separates sending files from waiting for the server. A retry keeps the brief and sources. The run screen shows the latest update at each active stage and puts the progress log in a disclosure with grouped milestones and raw events. **Build run** reopens an active run and **View latest build** remains available after it finishes. Results and source coverage link from the completion screen.

Build results show totals for Passed, Failed, and Unscored. The initial filter surfaces cases that need attention. Those cases show the issue and a suggested next step immediately. Opening a case reveals the expected behavior, recorded reply, and source excerpts. Source coverage gaps link to Sources. The build results read the selected scorecard and the expected answers from the frozen evaluation cases. A source revision keeps the earlier replay and current evidence checks available for review.

## Reference decisions

| Reference | Applied to ForgeAI |
| --- | --- |
| [shadcn/ui](https://ui.shadcn.com/) and [theming](https://ui.shadcn.com/docs/theming) | Use actual New York v4 Radix primitives from the official registry. The app uses the upstream Button, Card, Tabs, Dialog, Sheet, Sidebar, forms, menu and alert components. Shared semantic variables control color and radius. |
| [shadcn sidebar block](https://ui.shadcn.com/blocks/sidebar) | Group saved chats under collapsible agent rows. Highlight the active chat and put rename and delete in its row menu. Show other row menus on hover, keyboard focus or touch. Open the same history in a Sheet at narrow widths. |
| [shadcn Input Group](https://ui.shadcn.com/docs/components/radix/input-group) · [Claude](https://claude.com/product/overview) · [ChatGPT](https://chatgpt.com/overview/) | Center the transcript and group writing and actions in a single rounded composer. ForgeAI puts sources and version context beside the conversation. |
| [Ponder](https://www.landing.love/sites/ponder/) and [Feather](https://www.landing.love/sites/feather-2/) | Give the product example prominent space beside concise landing copy. Use the source document and answer as the material people see. |
| [Fontshare Switzer](https://www.fontshare.com/fonts/switzer) | Use one variable sans-serif family for headings, controls and long-form answers. Use regular body text, semibold headings, and clear word spacing. |
| [Vue Bits Threads](https://vue-bits.dev/backgrounds/threads) | Confine the grayscale lines to the landing example and sign-in illustration. Let the pattern settle after four seconds, start with a still frame for reduced motion, and use a captured Threads frame where WebGL is unavailable. [Upstream license](https://github.com/DavidHDev/vue-bits/blob/main/LICENSE.md) |
| [Vue Bits Dither](https://vue-bits.dev/backgrounds/dither) | Use a grayscale halftone field behind the build illustration. The motion settles after a short introduction and the still pattern supports reduced motion. |
| [Vue Bits Dot Grid](https://vue-bits.dev/backgrounds/dot-grid) | Fade a grayscale grid across the source tray and around the mark in an empty chat. Disable pointer motion when reduced motion is enabled and use a static grid when WebGL is unavailable. |

## Tokens

Use shadcn’s standard **Neutral** palette. Light mode combines white and soft gray surfaces. Dark mode uses charcoal and gray. Destructive labels and the sidebar's primary token use neutral values throughout the app. Text inputs and focus indicators have stronger gray edges for visibility. [Official Neutral palette](https://ui.shadcn.com/r/colors/neutral.json)

| Role | Light | Dark |
| --- | --- | --- |
| Background | `oklch(1 0 0)` | `oklch(0.145 0 0)` |
| Foreground | `oklch(0.145 0 0)` | `oklch(0.985 0 0)` |
| Card | `oklch(1 0 0)` | `oklch(0.205 0 0)` |
| Primary button | `oklch(0.205 0 0)` | `oklch(0.922 0 0)` |
| Primary foreground | `oklch(0.985 0 0)` | `oklch(0.205 0 0)` |
| Muted surface | `oklch(0.97 0 0)` | `oklch(0.269 0 0)` |
| Muted text | `oklch(0.556 0 0)` | `oklch(0.708 0 0)` |
| Border | `oklch(0.922 0 0)` | `oklch(1 0 0 / 10%)` |
| Workspace topbar, sidebar and chat | `oklch(1 0 0)` | `oklch(0.145 0 0)` |

Use `--radius: .625rem` as the base. The landing CTAs, account action and principal builder controls use fully rounded ends. Tabs, files and history use standard shadcn spacing and radius. Use plain button labels for navigation and reserve icons for compact actions such as theme, close, file and history.

The ForgeAI symbol shapes a folded document into an F. Grayscale faces and a visible edge give it depth. Use graphite on light surfaces and silver on dark surfaces. Check the open F silhouette at 16 px for favicons and pair the symbol with the wordmark in navigation. Cursor’s faceted app icon served as a lighting reference. [Graphite symbol](design/forgeai-symbol.svg) · [Silver symbol](design/forgeai-symbol-dark.svg) · [Cursor brand guidelines](https://cursor.com/brand)

The source document icon uses the same fold and depth on a stack of pages. Use the graphite and silver versions in the upload tray and Sources heading. Use simple glyphs for individual file types, removals and citations. [Graphite documents](design/forgeai-source-documents.svg) · [Silver documents](design/forgeai-source-documents-dark.svg)

The faceted check seal appears when a build or revision finishes. Check outcomes are shown in Build results. [Graphite check seal](design/forgeai-check-seal.svg) · [Silver check seal](design/forgeai-check-seal-dark.svg)

The sidebar toggle uses a panel outline with an inset stripe that expands when the sidebar opens. Its accessible label describes the next action. The Sign in control uses a single-color ForgeAI glyph with the same folded corner as the wordmark. [Sign-in glyph](design/forgeai-entry.svg)

## Component map

| Screen | Primitives used |
| --- | --- |
| Landing and public example | Button, Card, Tabs and Dropdown Menu. Put the selected question, answer and exact source in one responsive panel. |
| Sign-in | Sheet and Button. Offer Google sign-in and announce progress and completion. Restore focus to the entry button if the user closes the sheet. |
| Builder and progress | Label, Input Group, Textarea, Input, Alert, Checkbox, Collapsible and Progress. Keep the primary action at the end of the form and show the current run stage. |
| Workspace | Sidebar, SidebarMenu, Sheet, Tabs, Input Group, Dropdown Menu and Alert Dialog. Group history, use Enter to send and Shift+Enter for a newline, and confirm a chat deletion with its own dialog. |
| Evidence and results | Alert, Collapsible, select and Button. Show evaluator totals, filters, and next steps. Put the expected behavior and recorded reply in the case disclosure and keep the ZIP action in Build results. |
| Source revisions | Dialog, Progress, Table and Button. Mark the draft, show its replay and apply it through an explicit approval action. |

The public example uses fictional sources and recorded replies. Actual builds use job events and the current scorecard. The existing React and Vite app keeps shadcn primitives in `web/src/components/ui/` and uses Vue Bits for the landing illustration, source tray, sign-in and build stages. Switzer is served by Fontshare. [Vite setup](https://ui.shadcn.com/docs/installation/vite) · [Fontshare Switzer](https://www.fontshare.com/fonts/switzer)

## Verification

Check both themes and mobile layouts. Verify that the question control receives focus from **Try an example**, the evidence panel names the missing document when a sample has a gap, the sidebar opens as a Sheet on small screens, dropdown actions work with a keyboard and the sample flow reaches a visible build result. Check the still frame with reduced motion and with WebGL unavailable.
