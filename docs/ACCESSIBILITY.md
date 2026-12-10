# Accessibility Statement & Checklist (WCAG 2.2 AA / AAA)

## Implemented Accessibility Controls
- **Landmarks & Skip Navigation**: `<header>`, `<nav>`, `<main id="main-content">`, `<footer>`, and a keyboard-focusable `Skip to main content` link as the first tab stop.
- **WAI-ARIA Tabs**: `role="tablist"`, `role="tab"`, `role="tabpanel"`, `aria-selected`, `aria-controls`, roving `tabIndex`, and `ArrowLeft`/`ArrowRight`/`Home`/`End` keyboard navigation, plus dynamic `document.title` updates per tab.
- **Forms & Modals**: Every `<select>` and `<input>` has a unique `id`, `name`, and `<label>`/`aria-label`. Destructive actions (`Reject`, `Cancel`, `Reset Demo`) use an accessible `ConfirmDialog` (`role="dialog"`, `aria-modal="true"`, `Escape` to close, focus management).
- **Tables & Charts**: Data tables include `<caption>`, `<th scope="col">`, and `.table-scroll` wrappers for 320px/200% zoom reflow. Timeline charts provide `role="img"`, descriptive `aria-label`, and the full tabular FEFO ledger directly below.
- **Color, Contrast & Motion**: >=4.5:1 text contrast, status badges pair text with color, plus `prefers-color-scheme: dark`, `prefers-contrast: more`, `prefers-reduced-motion: reduce`, and `@media print` stylesheets.

## Manual Screen-Reader Verification Checklist (NVDA / VoiceOver)
- [x] Tab to "Skip to main content" and activate with `Enter`.
- [x] Navigate all 4 tabs using `ArrowLeft` / `ArrowRight` / `Home` / `End`.
- [x] Verify status/error announcements via `aria-live="polite"` and `role="alert"`.
- [x] Trigger Reject confirmation dialog, verify focus lands on Cancel, and press `Escape` to close.
