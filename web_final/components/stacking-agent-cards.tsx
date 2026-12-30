"use client"

import { useEffect, useRef, useState } from "react"
import { StackingCardArtwork } from "@/components/stacking-card-artwork"

const AGENTS = [
  {
    label: "VOICE",
    title: "One call away.",
    desc: "Your agents call you when decisions matter. Speak naturally and let work continue.",
    details: [{ name: "Telnyx", description: "Voice calling" }, { name: "Deepgram", description: "Speech intelligence" }],
    art: "voice",
  },
  {
    label: "MESSAGING",
    title: "Always within reach.",
    desc: "Receive questions and respond through Discord without returning to your terminal.",
    details: [{ name: "Discord", description: "Direct messaging" }, { name: "Async", description: "Respond anywhere" }],
    art: "discord",
  },
  {
    label: "ORCHESTRATION",
    title: "Work in sync.",
    desc: "Delegate your backlog. NOX coordinates workers, manages dependencies, and oversees execution.",
    details: [{ name: "Codex", description: "Agent execution" }, { name: "GitHub", description: "Issue orchestration" }],
    art: "orchestration",
  },
  {
    label: "CONTINUITY",
    title: "Right where you left off.",
    desc: "Your decisions reach the original worker, preserving context and resuming execution.",
    details: [{ name: "Persistent", description: "Agent sessions" }, { name: "Contextual", description: "Session resumption" }],
    art: "continuity",
  },
  {
    label: "INFRASTRUCTURE",
    title: "While you sleep.",
    desc: "Your agent lives on persistent cloud infrastructure, independent of your terminal.",
    details: [{ name: "Sprites", description: "Persistent execution" }, { name: "Connectors", description: "Secure integrations" }],
    art: "infrastructure",
  },
] as const

const STICKY_TOP   = 80   // matches top: 80px on first card
const STICKY_STEP  = 16   // each card stacks 16px lower
const SCALE_STEP   = 0.04 // scale reduction per card stacked on top
const OFFSET_STEP  = 8    // px pushed down per card stacked on top

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center px-3 py-1 rounded-full text-[11px] tracking-widest font-sans text-black/60 bg-black/[0.04]">
      {children}
    </span>
  )
}

export function StackingAgentCards() {
  const cardRefs = useRef<(HTMLDivElement | null)[]>([])
  // depth[i] = 0..N how many cards are currently stacked on top of card i
  const [depth, setDepth] = useState<number[]>(AGENTS.map(() => 0))

  useEffect(() => {
    let rafId = 0
    function updateDepth() {
      rafId = 0
      setDepth(prev => {
        const nextDepth = AGENTS.map((_, i) => {
          // Count how many cards j > i are currently in sticky position (i.e. have scrolled past card i)
          let count = 0
          for (let j = i + 1; j < AGENTS.length; j++) {
            const el = cardRefs.current[j]
            if (!el) continue
            const rect = el.getBoundingClientRect()
            const stickyTopJ = STICKY_TOP + j * STICKY_STEP
            // Card j is "on top of" card i when it has reached its sticky position
            if (rect.top <= stickyTopJ + 2) count++
          }
          return count
        })
        const unchanged = nextDepth.every((v, i) => v === prev[i])
        return unchanged ? prev : nextDepth
      })
    }
    function onScroll() {
      if (rafId) return
      rafId = requestAnimationFrame(updateDepth)
    }

    window.addEventListener("scroll", onScroll, { passive: true })
    updateDepth()
    return () => {
      window.removeEventListener("scroll", onScroll)
      if (rafId) cancelAnimationFrame(rafId)
    }
  }, [])

  return (
    <div className="flex flex-col" style={{ perspective: "1400px", perspectiveOrigin: "50% 0%" }}>
      {AGENTS.map((agent, i) => {
        const d         = depth[i]
        const scale     = 1 - d * SCALE_STEP
        const translateY = d * OFFSET_STEP

        return (
          <div
            key={agent.label}
            ref={el => { cardRefs.current[i] = el }}
            className="sticky mb-4"
            style={{ top: `${STICKY_TOP + i * STICKY_STEP}px`, zIndex: 10 + i }}
          >
            <div
              style={{
                transform:      `scale(${scale}) translateY(${translateY}px)`,
                transformOrigin: "top center",
                transition:     "transform 0.3s cubic-bezier(0.16,1,0.3,1)",
                willChange:     "transform",
              }}
            >
              <div className="group relative bg-[#faf9f7] rounded-2xl border border-black/[0.07] overflow-hidden cursor-pointer">

                <StackingCardArtwork art={agent.art} front={d === 0} />

                {/* Text content */}
                <div className="relative z-10 p-8">
                  <div className="md:max-w-[60%]">
                    <div className="flex items-start justify-between mb-6">
                      <Tag>{agent.label}</Tag>
                    </div>
                    <h3 className="text-xl font-light mb-3">{agent.title}</h3>
                    <p className="mb-8 min-h-[4lh] text-sm leading-relaxed text-black/60 min-[375px]:min-h-[3lh] sm:min-h-[2lh] md:min-h-[3lh] lg:min-h-[2lh]">
                      {agent.desc}
                    </p>
                  </div>
                  <div className="flex gap-8 border-t border-black/[0.06] pt-6 max-[374px]:gap-4">
                    {agent.details.map(({ name, description }) => (
                      <div key={name}>
                        <div className="text-2xl font-light max-[349px]:text-xl/8">{name}</div>
                        <div className="mt-0.5 text-[11px] tracking-widest text-black/60">{description}</div>
                      </div>
                    ))}
                  </div>
                </div>

              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}
