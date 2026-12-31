import { useEffect, useRef, useState } from "react"
import styles from "./stacking-card-artwork.module.css"

const IMAGE_DIRECTORY = "/images/nox-features"

const ART_DESCRIPTIONS = {
  voice: "An iridescent glass phone handset over concentric signal rings",
  discord: "The standalone Discord Clyde symbol sculpted from glass",
  orchestration: "An architectural glass cube linked to three smaller cubes",
  continuity: "An infinity loop sculpted from iridescent optical glass",
  infrastructure: "A crescent moon sculpted from transparent optical glass",
}

type Artwork = keyof typeof ART_DESCRIPTIONS

function ArtworkMotion({ art }: { art: Artwork }) {
  switch (art) {
    case "voice":
      return (
        <>
          <ellipse className={styles.ring} cx="953" cy="645" rx="547" ry="114" stroke="#fff8ff" strokeWidth="6" />
          <ellipse className={`${styles.ring} ${styles.secondRing}`} cx="953" cy="645" rx="570" ry="119" stroke="#edfaff" strokeWidth="4" />
          <image className={styles.handset} href={`${IMAGE_DIRECTORY}/voice-handset.webp`} x="47" y="36" width="1505" height="847" />
        </>
      )
    case "discord":
      return <image className={styles.bubble} href={`${IMAGE_DIRECTORY}/discord-bubble.webp`} x="1125" y="99" width="355" height="200" />
    case "orchestration":
      return (
        <g className={styles.routes} stroke="#fff9ff" strokeWidth="8" strokeLinecap="round">
          <path className={styles.signal} pathLength="100" d="M781 484 570 599" />
          <path className={styles.signal} pathLength="100" d="M1148 348 1370 231" />
          <path className={styles.signal} pathLength="100" d="M1086 507 1310 614" />
        </g>
      )
    case "continuity":
      return (
        <path
          className={styles.loop}
          pathLength="100"
          stroke="#fff8f0"
          strokeWidth="10"
          strokeLinecap="round"
          d="M958 453 C1065 363 1175 253 1285 255 C1395 254 1461 332 1461 434 C1461 536 1387 615 1272 619 C1153 624 1035 526 958 453 C873 375 753 268 639 268 C526 268 447 335 444 438 C439 546 509 610 629 610 C742 611 855 536 958 453 Z"
        />
      )
    case "infrastructure":
      return (
        <path
          className={styles.moon}
          pathLength="100"
          stroke="#fff8ed"
          strokeWidth="12"
          strokeLinecap="round"
          d="M1054 119 C851 136 694 255 645 397 C597 539 682 700 844 742 C1032 791 1213 682 1292 476"
        />
      )
  }
}

export function StackingCardArtwork({ art, front }: { art: Artwork; front: boolean }) {
  const artworkRef = useRef<HTMLDivElement>(null)
  const [inView, setInView] = useState(false)

  useEffect(() => {
    const artwork = artworkRef.current
    if (!artwork) return
    const observer = new IntersectionObserver(([entry]) => {
      setInView(entry.intersectionRatio >= 0.2)
    }, { threshold: 0.2 })
    observer.observe(artwork)
    return () => observer.disconnect()
  }, [])

  return (
    <div
      ref={artworkRef}
      data-feature-art={art}
      data-motion-active={inView && front}
      className={`${styles.artwork} pointer-events-none relative h-52 w-full overflow-hidden md:absolute md:inset-y-0 md:right-0 md:h-auto md:w-1/2`}
    >
      <div className={styles.scene}>
        <img
          src={`${IMAGE_DIRECTORY}/${art}.webp`}
          alt={ART_DESCRIPTIONS[art]}
          loading="lazy"
          decoding="async"
          className="absolute inset-0 size-full object-cover object-center"
        />
        <svg
          aria-hidden="true"
          viewBox="0 0 1672 941"
          preserveAspectRatio="xMidYMid slice"
          fill="none"
          className="absolute inset-0 size-full"
        >
          <ArtworkMotion art={art} />
        </svg>
      </div>
      <div className={styles.desktopFade} />
    </div>
  )
}
