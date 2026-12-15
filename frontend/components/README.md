# UI Component Inventory

All components under `components/ui/` come from established component libraries:

- **shadcn/ui** (`npx shadcn@latest add ...`, `base-nova` style):
  `accordion`, `alert`, `alert-dialog`, `avatar`, `badge`, `breadcrumb`, `button`, `calendar`, `card`, `chart`, `command`, `dialog`, `dropdown-menu`, `empty`, `field`, `hover-card`, `input`, `input-group`, `input-otp`, `kbd`, `label`, `navigation-menu`, `popover`, `progress`, `resizable`, `scroll-area`, `select`, `separator`, `sheet`, `sidebar`, `skeleton`, `slider`, `sonner`, `switch`, `table`, `tabs`, `textarea`, `toggle`, `toggle-group`, `tooltip`
- **Magic UI**:
  - `animated-beam` (`https://magicui.design/r/animated-beam.json`)
  - `animated-shiny-text` (`https://magicui.design/r/animated-shiny-text.json`)
  - `blur-fade` (`https://magicui.design/r/blur-fade.json`)
  - `border-beam` (`https://magicui.design/r/border-beam.json`)
  - `number-ticker` (`https://magicui.design/r/number-ticker.json`)
- **Aceternity UI**:
  - `bento-grid`
  - `resizable-navbar` (`https://ui.aceternity.com/registry/resizable-navbar.json`)
  - `sticky-scroll-reveal` (`https://ui.aceternity.com/registry/sticky-scroll-reveal.json`)
- **React Bits**:
  - `DotGrid` (`components/DotGrid.tsx`) — scoped to landing hero only, pauses off-screen and under `prefers-reduced-motion`.
