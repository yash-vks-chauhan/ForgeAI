import { useState } from 'react'
import { ArrowDown, ArrowRight, CircleCheck, Files, MessageCircle, SquarePen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { MotionTabs } from './MotionTabs.jsx'
import { Tabs, TabsContent, TabsTrigger } from '@/components/ui/tabs'
import { LandingBackdrop } from './backdrops.jsx'
import { Mark } from './Brand.jsx'
import { PublicSample } from './PublicSample.jsx'
import { SkeletonBlock, SkeletonLines } from './LoadingSkeleton.jsx'
import builder from '../design/landing/build.webp'
import builderLight from '../design/landing/build-light.webp'
import chat from '../design/landing/chat.webp'
import chatLight from '../design/landing/chat-light.webp'
import sources from '../design/landing/sources.webp'
import sourcesLight from '../design/landing/sources-light.webp'
import results from '../design/landing/checks.webp'
import resultsLight from '../design/landing/checks-light.webp'
import phoneHero from '../design/landing/mobile/hero-dark.webp'
import phoneHeroLight from '../design/landing/mobile/hero-light.webp'
import phoneBuilder from '../design/landing/mobile/build-dark.webp'
import phoneBuilderLight from '../design/landing/mobile/build-light.webp'
import phoneChat from '../design/landing/mobile/chat-dark.webp'
import phoneChatLight from '../design/landing/mobile/chat-light.webp'
import phoneSources from '../design/landing/mobile/sources-dark.webp'
import phoneSourcesLight from '../design/landing/mobile/sources-light.webp'
import phoneResults from '../design/landing/mobile/checks-dark.webp'
import phoneResultsLight from '../design/landing/mobile/checks-light.webp'
import './landing.css'

const chatOnPhone = { dark: phoneChat, light: phoneChatLight, height: 720 }
const phoneMedia = '(max-width: 700px)'

const screens = [
  { id: 'build', label: 'Build', Icon: SquarePen, image: builder, lightImage: builderLight,
    phone: { dark: phoneBuilder, light: phoneBuilderLight, height: 882 },
    title: 'Describe the job. Add the sources.',
    detail: 'Set the agent’s scope in a brief and upload the policies, guides, or catalogues it should use.',
    alt: 'The ForgeAI builder with a library assistant brief and two Markdown source files.' },
  { id: 'sources', label: 'Sources', Icon: Files, image: sources, lightImage: sourcesLight,
    phone: { dark: phoneSources, light: phoneSourcesLight, height: 748 },
    title: 'See what your documents cover.',
    detail: 'Preview indexed files and find out which parts of the brief need more evidence.',
    alt: 'The Sources tab flags missing evidence for branch opening hours and lists the two indexed files.' },
  { id: 'checks', label: 'Build results', Icon: CircleCheck, image: results, lightImage: resultsLight,
    phone: { dark: phoneResults, light: phoneResultsLight, height: 810 },
    title: 'Review the checks before you share.',
    detail: 'See which checks passed, inspect each recorded answer, and download the run as a ZIP.',
    alt: 'The Build results tab reports passed and failed checks and shows the question that needs attention.' },
  { id: 'chat', label: 'Test chat', Icon: MessageCircle, image: chat, lightImage: chatLight,
    phone: chatOnPhone,
    title: 'Open the evidence behind an answer.',
    detail: 'Ask the agent a real question and inspect the cited passage alongside its reply.',
    height: 720, alt: 'Paperbridge Library answers a question about borrowing books and shows its supporting loan policy.' },
]

function ProductScreenshot({ desktop, desktopHeight, phone, alt, layout, eager = false }) {
  const [loaded, setLoaded] = useState(null)
  const [failed, setFailed] = useState(null)
  const state = loaded?.request === desktop ? 'ready' : failed === desktop ? 'failed' : 'loading'
  const previous = state === 'ready' ? loaded.previous : loaded?.src
  return <div className="landing-window" data-image-state={state} aria-busy={state === 'loading'}
    style={{ '--desktop-image-ratio': `1440 / ${desktopHeight}`, '--phone-image-ratio': `390 / ${phone.height}` }}>
    {state !== 'failed' && previous && <img className="landing-previous-shot" src={previous} alt="" aria-hidden="true" />}
    <picture key={desktop}>
      <source media={phoneMedia} srcSet={phone.src} width="390" height={phone.height} />
      <img src={desktop} width="1440" height={desktopHeight} alt={alt}
        loading={eager ? 'eager' : 'lazy'} decoding={eager ? 'auto' : 'async'}
        fetchPriority={eager ? 'high' : 'auto'}
        onLoad={(event) => {
          const src = event.currentTarget.currentSrc
          setLoaded((prior) => ({ request: desktop, src, previous: prior?.request !== desktop ? prior?.src : prior.previous }))
        }}
        onError={() => setFailed(desktop)} />
    </picture>
    {state === 'loading' && !loaded && <div className="landing-image-skeleton" data-layout={layout} aria-hidden="true">
      <SkeletonLines className="landing-skeleton-sidebar" widths={[78, 66, 81]} />
      <div className="landing-skeleton-content">
        <SkeletonBlock width="34%" height="10px" />
        <SkeletonBlock className={layout === 'chat' ? 'landing-skeleton-question' : 'landing-skeleton-panel'}
          width={layout === 'chat' ? '48%' : '95%'} height={layout === 'chat' ? '32px' : 'clamp(43px, 7vw, 90px)'} radius="10px" />
        <SkeletonLines className={layout === 'chat' ? 'landing-skeleton-answer' : ''} widths={[79, 88, 51]} />
        <SkeletonBlock width="30%" height="18px" radius="7px" />
      </div>
    </div>}
    {state === 'failed' && <div className="landing-image-fallback" role="status">This screenshot couldn’t load.</div>}
  </div>
}

function BuildButton({ access, canBuild }) {
  return <Button type="button" size="lg" className="landing-primary" onClick={access} disabled={!canBuild}>
    Build an agent <ArrowRight aria-hidden="true" />
  </Button>
}

export function Landing({ access, canBuild, dark }) {
  const tone = dark ? 'dark' : 'light'
  const heroImage = dark ? chat : chatLight

  return (
    <>
      <main className="landing">
        <section className="landing-hero" aria-labelledby="forge-headline">
          <LandingBackdrop dark={dark} />
          <div className="landing-hero-copy landing-in">
            <h1 id="forge-headline">Turn documents <span>into AI agents.</span></h1>
            <p>Give ForgeAI a brief and source files. Get an agent you can test in chat, with citations you can open and checks you can review.</p>
            <div className="landing-actions">
              <BuildButton access={access} canBuild={canBuild} />
              <Button asChild size="lg" variant="outline" className="landing-secondary landing-desktop-only">
                <a href="#forge-how">See how it works <ArrowDown aria-hidden="true" /></a>
              </Button>
              <Button asChild size="lg" variant="outline" className="landing-secondary landing-phone-only">
                <a href="#forge-example">Try a sample</a>
              </Button>
            </div>
          </div>
          <figure className="landing-feature landing-in">
            <ProductScreenshot desktop={heroImage} desktopHeight={720} layout="chat"
              phone={{ src: dark ? phoneHero : phoneHeroLight, height: 556 }} alt={screens[3].alt} eager />
            <figcaption>Paperbridge Library in ForgeAI’s test chat</figcaption>
          </figure>
        </section>

        <section className="landing-section" id="forge-how" aria-labelledby="landing-workflow">
          <h2 id="landing-workflow">From brief to tested agent.</h2>
          <Tabs defaultValue="build" className="landing-workflow">
            <MotionTabs aria-label="ForgeAI workflow">
              {screens.map(({ id, label, Icon }) => (
                <TabsTrigger key={id} value={id}><Icon aria-hidden="true" />{label}</TabsTrigger>
              ))}
            </MotionTabs>
            {screens.map(({ id, label, image, lightImage, phone, title, detail, height = 900, alt }) => {
              const screenshot = dark ? image : lightImage
              const phoneImage = phone[tone]
              return (
                <TabsContent key={id} value={id} className="landing-screen">
                  <div className="landing-screen-copy">
                    <h3>{title}</h3>
                    <p>{detail}</p>
                    <a className="landing-desktop-only" href={screenshot} target="_blank" rel="noreferrer">View {label.toLowerCase()} screenshot <ArrowRight size={14} aria-hidden="true" /></a>
                    <a className="landing-phone-only" href={phoneImage} target="_blank" rel="noreferrer">View {label.toLowerCase()} screenshot <ArrowRight size={14} aria-hidden="true" /></a>
                  </div>
                  <ProductScreenshot desktop={screenshot} desktopHeight={height} layout={id}
                    phone={{ src: phoneImage, height: phone.height }} alt={alt} />
                </TabsContent>
              )
            })}
          </Tabs>
        </section>

        <section className="landing-section landing-example" id="forge-example" aria-labelledby="landing-example-title">
          <div className="landing-section-copy">
            <h2 id="landing-example-title">Try a sample agent.</h2>
            <p>Explore how ForgeAI answers from sources and handles missing information.</p>
          </div>
          <PublicSample />
        </section>

        <section className="landing-section landing-close" aria-labelledby="landing-close-title">
          <h2 id="landing-close-title">Build with your own documents.</h2>
          <BuildButton access={access} canBuild={canBuild} />
        </section>
      </main>
      <footer className="landing-footer">
        <span><Mark size={21} />ForgeAI</span>
        <a href="#forge-headline">Back to top</a>
      </footer>
    </>
  )
}
