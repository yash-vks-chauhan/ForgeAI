import { FileText, ListChecks, Moon, PanelLeft, Sun } from 'lucide-react'
import { Button } from '@/components/ui/button'
import graphiteMark from '../design/forgeai-symbol.svg'
import silverMark from '../design/forgeai-symbol-dark.svg'

export function Mark({ tone = "auto", size = 26 }) {
  return (
    <span className="forge-symbol" data-tone={tone} style={{ "--mark-size": `${size}px` }} aria-hidden="true">
      {tone !== "silver" && <img className="mark-graphite" src={graphiteMark} alt="" draggable={false} />}
      {tone !== "graphite" && <img className="mark-silver" src={silverMark} alt="" draggable={false} />}
    </span>
  )
}

export function ForgeGlyph({ source }) {
  const mask = `url("${source.replaceAll('"', "%22")}")`
  return <span className="forge-glyph" style={{ "--glyph-source": mask }} aria-hidden="true" />
}

export function ThemeButton({ dark, theme }) {
  return (
    <Button type="button" size="icon-sm" variant="ghost" className="theme-btn" aria-label="Switch color theme" aria-pressed={dark} onClick={theme}>
      {dark ? <Sun /> : <Moon />}
    </Button>
  )
}

export function Header({ view, go, dark, theme, openExample, openHow, showWorkspace, onRun, runReady }) {
  return (
    <header className="forge-header">
      <button type="button" className="forge-logo" onClick={() => go("home")} aria-label="ForgeAI home"><Mark />ForgeAI</button>
      <nav className="forge-nav" aria-label="Website navigation">
        {view === "home" && <><Button type="button" variant="ghost" size="sm" onClick={openExample}>Examples</Button><Button type="button" variant="ghost" size="sm" onClick={openHow}>How it works</Button></>}
      </nav>
      <div className="forge-header-actions">
        {onRun && <Button type="button" variant="ghost" size="sm" className="header-run" aria-label={runReady ? 'View latest build' : 'Build run'} onClick={onRun}>
          <ListChecks aria-hidden="true" /><span>{runReady ? 'View latest build' : 'Build run'}</span>
        </Button>}
        {view !== 'builder' && <ThemeButton dark={dark} theme={theme} />}
        {showWorkspace && <Button type="button" variant="outline" size="sm" onClick={() => go("workspace")}>{view === "run" && <PanelLeft aria-hidden="true" />}Workspace</Button>}
      </div>
    </header>
  )
}

export function FileRow({ name, children, type = name.split('.').at(-1).toUpperCase() }) {
  return (
    <li className="document-row">
      <span className="document-type" aria-hidden="true"><FileText />{type}</span>
      <span className="document-name">{name}</span>
      {children}
    </li>
  )
}
