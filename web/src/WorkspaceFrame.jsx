import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, Download, Ellipsis, Files, House, ListChecks, MessageCircle, Moon, PanelsTopLeft, Sun } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { MotionTabs } from './MotionTabs.jsx'
import { WorkspaceTransition } from './WorkspaceTransition.jsx'
import { Tabs, TabsTrigger } from '@/components/ui/tabs'
import { Mark } from './Brand.jsx'
import { WorkspaceChoiceMenu, WorkspaceMenu } from './WorkspaceChoiceMenu.jsx'
import { agentIdentity } from './agent-identity.js'

export function WorkspaceFrame({
  title, onHome, sidebar, view, onView, views, onVersion, versions, onUpdateSources,
  versionId, currentId, onTechnical, onNewChat, onWorkspace, dark, onThemeChange, canDownload, onDownload, downloading, onRun, runReady, contentRef, children,
}) {
  const [open, setOpen] = useState(() => {
    try { return sessionStorage.getItem('forgeai-sidebar') !== 'closed' } catch { return true }
  })
  const [mobile, setMobile] = useState(false)
  const frame = useRef(null)
  const sidebarId = useId()
  const mobileToggle = useRef(null)
  const skipReturnFocus = useRef(false)
  const sidebarLabel = open ? 'Collapse sidebar' : 'Expand sidebar'
  const index = versions?.findIndex(({ id }) => id === versionId) ?? -1
  const { title: displayTitle, subtitle, Icon } = agentIdentity(title)
  const versionStatus = versions?.map((entry) => entry.id === currentId ? 'Current' : entry.approved ? 'Previous' : 'Draft')
  const versionOptions = versions?.map((entry, position) => [entry.id, `Version ${position + 1}`, versionStatus[position]])

  useEffect(() => {
    const desktop = window.matchMedia('(width > 700px)')
    function closeOnDesktop(event) {
      if (event.matches) setMobile(false)
    }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])

  useLayoutEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
  }, [view, versionId])

  useEffect(() => {
    const viewport = window.visualViewport
    const shell = frame.current
    if (view !== 'chat' || !viewport || !shell) return undefined

    function fitComposer() {
      if (viewport.scale === 1) shell.style.setProperty('--chat-viewport', `${viewport.height}px`)
      else shell.style.removeProperty('--chat-viewport')
    }

    fitComposer()
    viewport.addEventListener('resize', fitComposer)
    return () => {
      viewport.removeEventListener('resize', fitComposer)
      shell.style.removeProperty('--chat-viewport')
    }
  }, [view])

  function toggle() {
    setOpen(!open)
    try { sessionStorage.setItem('forgeai-sidebar', open ? 'closed' : 'open') } catch { /* Storage can be disabled. */ }
  }

  function finishMobile() {
    skipReturnFocus.current = true
    setMobile(false)
  }

  return (
    <Tabs ref={frame} className="workspace-shell" data-page={versions?.length ? 'agent' : title ? 'sample' : 'welcome'} data-sidebar-open={open} data-view={view} value={view} onValueChange={onView}>
      <Button type="button" variant="ghost" size="icon-sm" className="workspace-toggle desktop-history"
        aria-label={sidebarLabel} aria-expanded={open} aria-controls={sidebarId} title={sidebarLabel} onClick={toggle}>
        <span className="workspace-panel-icon" aria-hidden="true" />
      </Button>
      <aside className="workspace-sidebar" id={sidebarId} inert={!open} aria-hidden={!open} aria-label="Chat history">
        <div className="workspace-rail">
          <div className="workspace-home">
            <button type="button" className="forge-logo" onClick={onHome} aria-label="ForgeAI home"><Mark size={24} />ForgeAI</button>
          </div>
          {sidebar()}
        </div>
      </aside>
      <header className="workspace-header">
        <div className="workspace-topbar workspace-inner">
          <Sheet open={mobile} onOpenChange={setMobile}>
            <SheetTrigger asChild>
              <Button ref={mobileToggle} type="button" variant="ghost" size="icon-sm" aria-label="Open sidebar" className="workspace-toggle mobile-history">
                <span className="workspace-panel-icon" aria-hidden="true" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="history-sheet" showCloseButton={false}
              onCloseAutoFocus={(event) => {
                if (!skipReturnFocus.current) return
                skipReturnFocus.current = false
                event.preventDefault()
              }}>
              <SheetHeader className="history-sheet-heading">
                <button type="button" className="forge-logo" onClick={onHome} aria-label="ForgeAI home"><Mark size={24} />ForgeAI</button>
                <SheetClose asChild>
                  <Button type="button" variant="ghost" size="icon-sm" className="workspace-toggle" aria-label="Close sidebar">
                    <span className="workspace-panel-icon is-open" aria-hidden="true" />
                  </Button>
                </SheetClose>
                <SheetTitle className="sr-only">Chat history</SheetTitle>
                <SheetDescription className="sr-only">Switch to a saved agent or start a chat.</SheetDescription>
              </SheetHeader>
              {sidebar(finishMobile, mobileToggle)}
            </SheetContent>
          </Sheet>
          <div className="workspace-identity">
            {versions?.length > 0 && <span className="workspace-identity-icon"><Icon size={17} aria-hidden="true" /></span>}
            <div>
              <h1 className="workspace-agent-title" title={title || undefined}>{title ? displayTitle : 'Workspace'}</h1>
              {versions?.length > 0 && <p>{subtitle}</p>}
            </div>
          </div>
          <div className="workspace-topbar-tools">
            {!title && <Button type="button" size="icon-sm" variant="ghost" aria-label="Back to home" title="Back to home" onClick={onHome}>
              <House aria-hidden="true" />
            </Button>}
            {title && !versions?.length && <Button type="button" size="sm" variant="outline" onClick={onWorkspace}>
              <ArrowLeft aria-hidden="true" />Workspace
            </Button>}
            {index >= 0 && (
              <WorkspaceChoiceMenu label="Agent version" value={versionId} options={versionOptions} onChange={onVersion}
                className="workspace-version">
                <span className="workspace-version-text">v{index + 1}<span>{versionStatus[index]}</span></span>
                <span className="workspace-version-compact" aria-hidden="true">v{index + 1}</span>
              </WorkspaceChoiceMenu>
            )}
            {onRun && <Button type="button" variant="ghost" size="icon-sm" onClick={onRun}
              aria-label={runReady ? 'View latest build' : 'Build run'} title={runReady ? 'View latest build' : 'Build run'}>
              <ListChecks aria-hidden="true" />
            </Button>}
            {(onTechnical || canDownload) && (
              <WorkspaceMenu label="Agent actions"
                trigger={<Button type="button" size="icon-sm" variant="ghost" aria-label="Agent actions" title="Agent actions"><Ellipsis /></Button>}
                items={[
                  ...(onTechnical ? [{ text: 'Technical details', icon: ListChecks, action: onTechnical }] : []),
                  ...(onUpdateSources ? [{ text: 'Update sources', icon: Files, action: onUpdateSources }] : []),
                  ...(canDownload ? [{ text: 'Download run ZIP', icon: Download, action: onDownload, disabled: downloading }] : []),
                  ...(onNewChat ? [{ text: 'New chat', icon: MessageCircle, action: onNewChat }] : []),
                  { text: 'Workspace', icon: PanelsTopLeft, action: onWorkspace },
                  { text: dark ? 'Light mode' : 'Dark mode', icon: dark ? Sun : Moon, action: onThemeChange },
                ]} />
            )}
          </div>
        </div>
        {views && (
          <div className="workspace-navigation workspace-inner">
            <MotionTabs aria-label="Workspace views">
              {views.chat && <TabsTrigger value="chat"><MessageCircle aria-hidden="true" />Test chat</TabsTrigger>}
              <TabsTrigger value="sources"><Files aria-hidden="true" />Sources</TabsTrigger>
              <TabsTrigger value="overview"><ListChecks aria-hidden="true" />Build results</TabsTrigger>
              <span className="workspace-underline" aria-hidden="true" />
            </MotionTabs>
          </div>
        )}
      </header>
      <WorkspaceTransition view={view} run={views && versionId} frame={frame}>
        <main className="workspace-main" ref={contentRef} tabIndex={-1}>
          <div className="workspace-inner">{children}</div>
        </main>
      </WorkspaceTransition>
    </Tabs>
  )
}
