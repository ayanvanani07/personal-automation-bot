# Phase 12.5 — UI/UX Refinement, Motion Design & Accessibility Guide

Phase 12.5 elevates the **Personal Automation Bot** React 18 + Electron desktop UI with a centralized GPU-friendly motion system, collapsible monochrome icon rail, tabular data density across heavy workspaces, layout-matched skeletons, dialog focus trapping, and verified scalability across `1280×720` through `2560×1440` desktop resolutions.

---

## 1. Centralized Design & Motion Tokens

Defined strictly in [variables.css](../desktop/src/styles/variables.css) and consumed via [motion.css](../desktop/src/styles/motion.css):

| Token / Variable | Value | Purpose |
| --- | --- | --- |
| `--duration-press` | `110ms` | Immediate button press scale (`0.985`) |
| `--duration-fast` | `140ms` | Hover, focus borders, list row highlights, rail tooltips |
| `--duration-dropdown` | `175ms` | Notification Center drawer & offline alert banner |
| `--duration-modal` | `200ms` | Dialog backdrop fade and modal scale/translate entrance |
| `--duration-page` | `210ms` | Route transition entrance (`opacity` + `5px` translateY) |
| `--duration-sidebar` | `220ms` | Smooth sidebar expansion & collapse (`236px` ↔ `60px`) |
| `--duration-panel` | `260ms` | Complex split panels and detail views |
| `--ease-standard` | `cubic-bezier(0.2, 0, 0, 1)` | Hover/state transitions |
| `--ease-smooth` | `cubic-bezier(0.16, 1, 0.3, 1)` | Decelerating entrances for routes, modals, overlays |
| `--ease-exit` | `cubic-bezier(0.4, 0, 1, 1)` | Compact exits |
| `--ease-spring` | `cubic-bezier(0.22, 1.08, 0.36, 1)` | Reserved spring curve |

All official Dark Monochrome colors (`#111111`, `#191919`, `#222222`, `#292929`, `#FFFFFF`, `#A0A0A0`, `#666666`, `#333333`, `#DC4545`) remain centralized in `variables.css` with zero hardcoded color values in component stylesheets.

---

## 2. Route Transitions & Shell Ergonomics

- **Page Transitions ([PageTransition.tsx](../desktop/src/components/UI/PageTransition.tsx) & [AppRoutes.tsx](../desktop/src/routes/AppRoutes.tsx))**: Wraps the active route view inside `.motion-route` keyed on `activeRoute`. Animations use compositor-only `opacity` and `translate3d` properties and do not delay interaction or duplicate views during rapid switching.
- **Collapsible Sidebar Icon Rail ([Sidebar.tsx](../desktop/src/components/Sidebar/Sidebar.tsx) & [Sidebar.css](../desktop/src/components/Sidebar/Sidebar.css))**: Toggles smoothly between expanded (`236px`) and icon rail (`60px`) using minimal custom monochrome stroke SVGs ([Icons.tsx](../desktop/src/components/UI/Icons.tsx)), left active indicator bars on `aria-current="page"`, accessible rail tooltips (`data-tooltip`), and `React.memo` render isolation.
- **Compact Desktop Header ([Header.tsx](../desktop/src/components/Header/Header.tsx))**: Fixed `56px` toolbar alignment, minimal section breadcrumb, `Ctrl+K` Command Palette button, WebSocket `Alerts` button with unread count badge, and animated active refresh indicator without width jitter.
- **Unified Content Frame ([MainLayout.css](../desktop/src/layouts/MainLayout/MainLayout.css))**: Enforces `--content-max-width: 1440px`, `scrollbar-gutter: stable`, and vertical-only scrolling with `overflow-x: hidden`.

---

## 3. Component & Workspace Refinements

- **Eliminated Card Bloat & Generic Copy**:
  - Replaced scattered 6-card KPI grids across `Dashboard`, `Scheduler`, `Integrations`, `Memory`, and `WorkflowIntelligence` with unified `.ui-stat-strip` segmented summary bars in [UI.css](../desktop/src/components/UI/UI.css).
  - Replaced generic marketing paragraphs and description-heavy quick-action cards on [Dashboard.tsx](../desktop/src/pages/Dashboard/Dashboard.tsx) with a compact **Quick Launch** strip and an aligned **Recent Activity** table.
- **Tabular Density (`Tools`, `Approvals`, `AutomationRunsPanel`, `History`)**:
  - Converted long vertical card stacks in [Tools.tsx](../desktop/src/pages/Tools/Tools.tsx), [Approvals.tsx](../desktop/src/pages/Approvals/Approvals.tsx), [AutomationRunsPanel.tsx](../desktop/src/features/automations/AutomationRunsPanel.tsx), and [History.tsx](../desktop/src/pages/History/History.tsx) into sticky-header `.ui-table-wrap` / `.ui-table` views with hover states, selection rings, and ellipsis truncation.
- **AI Assistant Polish ([Assistant.tsx](../desktop/src/pages/Assistant/Assistant.tsx))**:
  - Smart bottom-tracking scroll (`isNearBottomRef` threshold `80px`) preserves scroll position when reviewing older messages and reveals a `"Jump to latest"` action when new messages arrive.
  - Added a fixed-height 3-dot monochrome thinking indicator above the composer so processing states never shift panel layout.
- **Skeleton States ([Skeleton.tsx](../desktop/src/components/UI/Skeleton.tsx))**:
  - Replaced abrupt whole-page spinner swaps with layout-matched `DashboardSkeleton`, `PageSkeleton`, `TableSkeleton`, `DetailPanelSkeleton`, and `ConversationSkeleton` displayed solely on initial empty load.

---

## 4. Responsive Layout, Performance & Accessibility

- **Responsive Scalability**: Verified cleanly across `1280×720`, `1366×768`, `1440×900`, `1600×900`, `1920×1080`, and `2560×1440` using `clamp()`, `minmax()`, wrapping toolbars, and sticky inspector panels above `1060px` (`@media` single-column fallback below `1060px` / `1140px`).
- **Performance**: Stabilized `App.tsx` callbacks with `useCallback`, memoized `Sidebar` and `Header` with `React.memo`, replaced layout animations with GPU `transform`/`opacity` keyframes, removed inline styles from `CommandPalette.tsx`, and eliminated forced scroll resets.
- **Dialog A11y & Reduced Motion**: [useDialogA11y.ts](../desktop/src/hooks/useDialogA11y.ts) manages focus trapping, initial focus placement, `Escape` closing, and focus restoration across `ConfirmDialog`, `ApprovalDialog`, `EditScheduleModal`, `CommandPalette`, and `NotificationCenter` without delaying critical destructive confirmations. `@media (prefers-reduced-motion: reduce)` in `motion.css` disables non-essential motion universally.

---

## 5. UI Quality Testing Procedures

Automated verification runs via [test_desktop_ui_e2e.py](../backend/tests/e2e/test_desktop_ui_e2e.py) and [test_phase12_5_ux_and_responsive.py](../backend/tests/e2e/test_phase12_5_ux_and_responsive.py) alongside:

```powershell
.\scripts\test.ps1
.\scripts\build.ps1
```
