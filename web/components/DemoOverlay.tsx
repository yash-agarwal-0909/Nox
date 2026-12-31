"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { Play, Terminal, X } from "lucide-react";
import LiveDemoWorkspace from "@/components/LiveDemoWorkspace";
import SetupGuide from "@/components/SetupGuide";
import "./demo-overlay.css";

/* -------------------------------------------------------------------------- */
/*  Geometry + motion                                                         */
/* -------------------------------------------------------------------------- */

const EDGE_INSET = 24;
const BUBBLE_BORDER = 1;

// The central dock lens is the closed state of the morphing bubble.
const LENS_WIDTH = 112;
const LENS_HEIGHT = 68;
const LENS_RADIUS = 26;

const CLOSE_CHIP_SIZE = 44;

// Slightly under-damped so the morph feels liquid, without visible bounce.
const MORPH_SPRING = { stiffness: 96, damping: 19 };

// Content enters once the glass bubble is nearly open, then reverses before
// the bubble is allowed to contract.
const CONTENT_START = 0.94;
const CONTENT_ELEMENT_MS = 540;
const CONTENT_STAGGER_MS = 70;
const CONTENT_EXIT_RATE = 1.45;

type OverlayPhase =
  | "closed"
  | "opening"
  | "entering"
  | "open"
  | "exiting"
  | "closing";

type OverlayKind = "demo" | "setup";

const OVERLAYS = {
  demo: { label: "Try Demo", title: "Live demo", closeLabel: "Close demo" },
  setup: { label: "Setup Guide", title: "Setup guide", closeLabel: "Close setup guide" },
} satisfies Record<OverlayKind, { label: string; title: string; closeLabel: string }>;

const overlayKinds = ["demo", "setup"] as const;

const clamp01 = (value: number) => Math.min(1, Math.max(0, value));
const lerp = (from: number, to: number, progress: number) =>
  from + (to - from) * progress;
const smoothstep = (edge0: number, edge1: number, value: number) => {
  const t = clamp01((value - edge0) / (edge1 - edge0));
  return t * t * (3 - 2 * t);
};

type SpringState = { value: number; velocity: number };

function stepSpring(
  spring: SpringState,
  target: number,
  dt: number,
  stiffness: number,
  damping: number,
): boolean {
  const substeps = Math.max(1, Math.ceil(dt / (1 / 240)));
  const step = dt / substeps;

  for (let i = 0; i < substeps; i++) {
    const acceleration =
      stiffness * (target - spring.value) - damping * spring.velocity;
    spring.velocity += acceleration * step;
    spring.value += spring.velocity * step;
  }

  if (
    Math.abs(target - spring.value) < 0.0004 &&
    Math.abs(spring.velocity) < 0.004
  ) {
    spring.value = target;
    spring.velocity = 0;
    return true;
  }

  return false;
}

const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

/* -------------------------------------------------------------------------- */
/*  Component                                                                 */
/* -------------------------------------------------------------------------- */

export default function DemoOverlay() {
  const [kind, setKind] = useState<OverlayKind>("demo");
  const [phase, setPhase] = useState<OverlayPhase>("closed");
  const kindRef = useRef<OverlayKind>("demo");
  const phaseRef = useRef<OverlayPhase>("closed");
  const layerRef = useRef<HTMLDivElement>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const pillShadowRef = useRef<HTMLDivElement>(null);
  const buttonRefs = useRef<Record<OverlayKind, HTMLButtonElement | null>>({
    demo: null,
    setup: null,
  });
  const dockRef = useRef<HTMLDivElement>(null);
  const dockBaseRef = useRef<HTMLSpanElement>(null);
  const dockBrandRef = useRef<HTMLSpanElement>(null);
  const setupSlotRef = useRef<HTMLSpanElement>(null);
  const viewportRef = useRef({ width: 0, height: 0, setupX: 0, setupWidth: 0 });
  const open = phase !== "closed";

  const morphSpring = useRef<SpringState>({ value: 0, velocity: 0 });
  const morphTargetRef = useRef(0);
  const renderedMorphRef = useRef<number | null>(null);
  const contentTimeRef = useRef(0);
  const rafRef = useRef<number | null>(null);
  const lastFrameRef = useRef(0);
  const prefersReducedMotionRef = useRef(false);
  const videoStatesRef = useRef<
    Array<{ video: HTMLVideoElement; paused: boolean }>
  >([]);

  const setPhaseState = useCallback((next: OverlayPhase) => {
    phaseRef.current = next;
    setPhase(next);
  }, []);

  const pauseVideos = useCallback(() => {
    if (videoStatesRef.current.length) return;
    const videos = Array.from(
      document.querySelectorAll<HTMLVideoElement>("video"),
    );
    videoStatesRef.current = videos.map((video) => ({
      video,
      paused: video.paused,
    }));
    videos.forEach((video) => video.pause());
  }, []);

  const resumeVideos = useCallback(() => {
    const states = videoStatesRef.current;
    if (!states.length) return;
    videoStatesRef.current = [];
    states.forEach(({ video, paused }) => {
      if (!paused) {
        void video.play().catch(() => {
          // Autoplay may be refused after closing; leave the video paused.
        });
      }
    });
  }, []);

  const getAnimatedElements = useCallback(() => {
    return contentRef.current?.querySelectorAll<HTMLElement>(
      `[data-overlay-panel="${kindRef.current}"] [data-demo-anim]`,
    );
  }, []);

  const getContentTotal = useCallback(() => {
    const count = getAnimatedElements()?.length ?? 0;
    return CONTENT_ELEMENT_MS + CONTENT_STAGGER_MS * Math.max(0, count - 1);
  }, [getAnimatedElements]);

  const renderMorph = useCallback(() => {
    const bubble = bubbleRef.current;
    if (!bubble) return;

    const p = clamp01(morphSpring.current.value);
    if (p === renderedMorphRef.current) return;
    renderedMorphRef.current = p;

    const { width: viewportWidth, height: viewportHeight, setupX, setupWidth } = viewportRef.current;
    const openWidth = Math.max(1, viewportWidth - EDGE_INSET * 2);
    const openHeight = Math.max(1, viewportHeight - EDGE_INSET * 2);
    const currentKind = kindRef.current;
    const closedWidth = currentKind === "setup" ? setupWidth : LENS_WIDTH;
    const closedX = currentKind === "setup" ? setupX : viewportWidth / 2;

    // Scale the full-size glass shell so geometry animates on the compositor.
    const scaleX = lerp(closedWidth / openWidth, 1, p);
    const scaleY = lerp(LENS_HEIGHT / openHeight, 1, p);
    const openRadius = viewportWidth < 640 ? 32 : 40;
    const visualRadius = lerp(LENS_RADIUS, openRadius, p);
    const radiusX = Math.round(visualRadius / scaleX);
    const radiusY = Math.round(visualRadius / scaleY);

    const offsetX = (closedX - viewportWidth / 2) * (1 - p);
    bubble.style.transform = `translateX(${offsetX.toFixed(2)}px) scale3d(${scaleX.toFixed(5)}, ${scaleY.toFixed(5)}, 1)`;
    bubble.style.borderRadius = `${radiusX}px / ${radiusY}px`;
    bubble.style.opacity = smoothstep(0, 0.28, p).toFixed(4);

    // The lens shadow lives on a small static layer; only its opacity animates.
    if (pillShadowRef.current) {
      pillShadowRef.current.style.left = `${closedX}px`;
      pillShadowRef.current.style.width = `${closedWidth}px`;
      pillShadowRef.current.style.opacity = `${1 - smoothstep(0.15, 0.6, p)}`;
    }

    // The surrounding dock recedes as the lens grows, then returns on close.
    const dockFade = smoothstep(0.006, 0.14, p);
    if (dockRef.current) {
      dockRef.current.style.visibility = dockFade > 0.995 ? "hidden" : "visible";
    }
    if (dockBaseRef.current) {
      dockBaseRef.current.style.opacity = `${1 - dockFade}`;
      dockBaseRef.current.style.transform = `scale3d(${(1 - dockFade * 0.06).toFixed(4)}, ${(1 - dockFade * 0.04).toFixed(4)}, 1)`;
    }
    if (dockBrandRef.current) {
      dockBrandRef.current.style.opacity = `${1 - dockFade}`;
      dockBrandRef.current.style.transform = `translate3d(${(-dockFade * 10).toFixed(2)}px, 0, 0)`;
    }

    // Move the dock lens into the corner as it rounds into the close button.
    const cornerPadding = viewportWidth < 640 ? 14 : 22;
    const inset = EDGE_INSET + BUBBLE_BORDER + cornerPadding;
    const closedCenterY = viewportHeight - EDGE_INSET - LENS_HEIGHT / 2;
    for (const buttonKind of overlayKinds) {
      const button = buttonRefs.current[buttonKind];
      if (!button) continue;

      const current = buttonKind === currentKind;
      const progress = current ? p : 0;
      const startX = buttonKind === "setup" ? setupX : viewportWidth / 2;
      const startWidth = buttonKind === "setup" ? setupWidth : LENS_WIDTH;
      const width = lerp(startWidth, CLOSE_CHIP_SIZE, progress);
      const height = lerp(LENS_HEIGHT, CLOSE_CHIP_SIZE, progress);
      const centerX = lerp(startX, viewportWidth - inset - CLOSE_CHIP_SIZE / 2, progress);
      const centerY = lerp(closedCenterY, inset + CLOSE_CHIP_SIZE / 2, progress);
      const dockOffset = !current && buttonKind === "setup" ? dockFade * 10 : 0;

      button.style.left = "0px";
      button.style.top = "0px";
      button.style.bottom = "auto";
      button.style.width = `${width}px`;
      button.style.height = `${height}px`;
      button.style.borderRadius = `${lerp(LENS_RADIUS, CLOSE_CHIP_SIZE / 2, progress)}px`;
      button.style.transform = `translate3d(${(centerX - width / 2 + dockOffset).toFixed(2)}px, ${(centerY - height / 2).toFixed(2)}px, 0)`;
      button.style.opacity = current ? "1" : `${1 - dockFade}`;

      // Cross-fade the labels while the control travels upward.
      const labelOut = smoothstep(0.12, 0.42, progress);
      const closeIn = smoothstep(0.42, 0.68, progress);
      button.style.setProperty("--morph-lens-opacity", `${1 - smoothstep(0.02, 0.24, progress)}`);
      button.style.setProperty("--morph-chip-opacity", `${smoothstep(0.42, 0.86, progress)}`);
      button.style.setProperty("--morph-label-opacity", `${1 - labelOut}`);
      button.style.setProperty("--morph-label-offset", `${(-labelOut * 5).toFixed(2)}px`);
      button.style.setProperty("--morph-close-opacity", `${closeIn}`);
      button.style.setProperty("--morph-close-offset", `${((1 - closeIn) * 5).toFixed(2)}px`);
    }
  }, []);

  const renderFrame = useCallback(() => {
    renderMorph();
    // Staggered workspace entrance / reverse exit, driven by the same clock.
    const elements = getAnimatedElements();
    if (elements?.length) {
      const elapsed = contentTimeRef.current;
      elements.forEach((element, index) => {
        const local = clamp01(
          (elapsed - index * CONTENT_STAGGER_MS) / CONTENT_ELEMENT_MS,
        );
        const eased = 1 - Math.pow(1 - local, 3);
        const kind = element.dataset.demoAnim || "up";
        let x = 0;
        let y = 0;
        if (kind === "left") x = lerp(-26, 0, eased);
        else if (kind === "right") x = lerp(26, 0, eased);
        else if (kind === "down") y = lerp(-16, 0, eased);
        else y = lerp(18, 0, eased);

        element.style.opacity = local <= 0 ? "0" : eased >= 1 ? "1" : eased.toFixed(4);
        element.style.transform = `translate3d(${x.toFixed(2)}px, ${y.toFixed(2)}px, 0)`;
        element.style.visibility = local <= 0 ? "hidden" : "visible";
      });
    }
  }, [getAnimatedElements, renderMorph]);

  const kickAnimation = useCallback(() => {
    if (rafRef.current !== null) return;
    lastFrameRef.current = 0;

    const tick = (now: number) => {
      const previous = lastFrameRef.current;
      lastFrameRef.current = now;
      const dt =
        previous === 0 ? 1 / 60 : Math.min((now - previous) / 1000, 0.05);

      let morphDone = stepSpring(
        morphSpring.current,
        morphTargetRef.current,
        dt,
        MORPH_SPRING.stiffness,
        MORPH_SPRING.damping,
      );

      if (
        phaseRef.current === "opening" &&
        morphSpring.current.value >= CONTENT_START
      ) {
        contentTimeRef.current = 0;
        setPhaseState("entering");
      }

      if (phaseRef.current === "entering") {
        contentTimeRef.current += dt * 1000;
        const total = getContentTotal();
        if (contentTimeRef.current >= total) {
          contentTimeRef.current = total;
          setPhaseState("open");
        }
      }

      if (phaseRef.current === "exiting") {
        contentTimeRef.current = Math.max(
          0,
          contentTimeRef.current - dt * 1000 * CONTENT_EXIT_RATE,
        );
        if (contentTimeRef.current <= 0) {
          contentTimeRef.current = 0;
          morphTargetRef.current = 0;
          // The spring result above was evaluated against the old target.
          morphDone = false;
          setPhaseState("closing");
        }
      }

      renderFrame();

      if (phaseRef.current === "closing" && morphDone) {
        morphSpring.current.value = 0;
        morphSpring.current.velocity = 0;
        setPhaseState("closed");
        resumeVideos();
        rafRef.current = null;
        return;
      }

      if (phaseRef.current === "open" && morphDone) {
        rafRef.current = null;
        return;
      }

      if (phaseRef.current === "closed") {
        rafRef.current = null;
        return;
      }

      rafRef.current = requestAnimationFrame(tick);
    };

    rafRef.current = requestAnimationFrame(tick);
  }, [getContentTotal, renderFrame, resumeVideos, setPhaseState]);

  const beginOpen = useCallback(() => {
    const current = phaseRef.current;

    if (current === "closed" || current === "closing") {
      pauseVideos();

      if (prefersReducedMotionRef.current) {
        if (rafRef.current !== null) {
          cancelAnimationFrame(rafRef.current);
          rafRef.current = null;
        }
        morphTargetRef.current = 1;
        morphSpring.current.value = 1;
        morphSpring.current.velocity = 0;
        contentTimeRef.current = getContentTotal();
        setPhaseState("open");
        renderFrame();
        return;
      }

      morphTargetRef.current = 1;
      contentTimeRef.current = 0;
      setPhaseState("opening");
      kickAnimation();
      return;
    }

    if (current === "exiting") {
      if (prefersReducedMotionRef.current) {
        if (rafRef.current !== null) {
          cancelAnimationFrame(rafRef.current);
          rafRef.current = null;
        }
        contentTimeRef.current = getContentTotal();
        setPhaseState("open");
        renderFrame();
      } else {
        setPhaseState("entering");
        kickAnimation();
      }
    }
  }, [getContentTotal, kickAnimation, pauseVideos, renderFrame, setPhaseState]);

  const beginClose = useCallback(() => {
    const current = phaseRef.current;

    if (
      current !== "opening" &&
      current !== "entering" &&
      current !== "open"
    ) {
      return;
    }

    buttonRefs.current[kindRef.current]?.focus({ preventScroll: true });

    if (prefersReducedMotionRef.current) {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      morphTargetRef.current = 0;
      morphSpring.current.value = 0;
      morphSpring.current.velocity = 0;
      contentTimeRef.current = 0;
      setPhaseState("closed");
      resumeVideos();
      renderFrame();
      return;
    }

    if (current === "opening") {
      morphTargetRef.current = 0;
      setPhaseState("closing");
    } else if (current === "entering") {
      setPhaseState("exiting");
    } else {
      contentTimeRef.current = getContentTotal();
      setPhaseState("exiting");
    }

    kickAnimation();
  }, [getContentTotal, kickAnimation, renderFrame, resumeVideos, setPhaseState]);

  const toggle = useCallback((nextKind: OverlayKind) => {
    const current = phaseRef.current;
    if (current === "closed") {
      kindRef.current = nextKind;
      setKind(nextKind);
      renderedMorphRef.current = null;
      buttonRefs.current[nextKind]?.focus({ preventScroll: true });
    } else if (kindRef.current !== nextKind) {
      return;
    }

    if (current === "closed" || current === "closing" || current === "exiting") {
      beginOpen();
    } else {
      beginClose();
    }
  }, [beginClose, beginOpen]);

  // Reduced-motion preference.
  useEffect(() => {
    const mediaQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    prefersReducedMotionRef.current = mediaQuery.matches;

    const handleChange = (event: MediaQueryListEvent) => {
      prefersReducedMotionRef.current = event.matches;
    };

    mediaQuery.addEventListener("change", handleChange);
    return () => mediaQuery.removeEventListener("change", handleChange);
  }, []);

  // Resume the hero video if the overlay unmounts while open.
  useEffect(() => resumeVideos, [resumeVideos]);

  // Initial geometry + responsive recalculation.
  useIsomorphicLayoutEffect(() => {
    const syncViewport = () => {
      const setup = setupSlotRef.current?.getBoundingClientRect();
      viewportRef.current = {
        width: window.innerWidth,
        height: window.innerHeight,
        setupX: setup ? setup.left + setup.width / 2 : window.innerWidth / 2,
        setupWidth: Math.max(1, setup?.width ?? 96),
      };
      renderedMorphRef.current = null;
    };

    syncViewport();
    renderFrame();

    const handleResize = () => {
      syncViewport();
      if (rafRef.current === null) renderFrame();
    };

    window.addEventListener("resize", handleResize);
    window.addEventListener("orientationchange", handleResize);
    const visualViewport = window.visualViewport;
    visualViewport?.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("orientationchange", handleResize);
      visualViewport?.removeEventListener("resize", handleResize);

      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [renderFrame]);

  // Lock page scroll while the bubble is expanded.
  useEffect(() => {
    if (!open) return;

    const body = document.body;
    const html = document.documentElement;
    const scrollY = window.scrollY;
    const scrollbarWidth = window.innerWidth - html.clientWidth;

    const previous = {
      htmlOverflow: html.style.overflow,
      htmlScrollBehavior: html.style.scrollBehavior,
      bodyOverflow: body.style.overflow,
      bodyPosition: body.style.position,
      bodyTop: body.style.top,
      bodyLeft: body.style.left,
      bodyRight: body.style.right,
      bodyWidth: body.style.width,
      bodyPaddingRight: body.style.paddingRight,
      bodyBoxSizing: body.style.boxSizing,
    };

    html.style.overflow = "hidden";
    html.style.scrollBehavior = "auto";
    body.style.overflow = "hidden";
    body.style.position = "fixed";
    body.style.top = `-${scrollY}px`;
    body.style.left = "0";
    body.style.right = "0";
    body.style.width = "100%";
    body.style.boxSizing = "border-box";
    if (scrollbarWidth > 0) {
      body.style.paddingRight = `${scrollbarWidth}px`;
    }

    return () => {
      html.style.overflow = previous.htmlOverflow;
      body.style.overflow = previous.bodyOverflow;
      body.style.position = previous.bodyPosition;
      body.style.top = previous.bodyTop;
      body.style.left = previous.bodyLeft;
      body.style.right = previous.bodyRight;
      body.style.width = previous.bodyWidth;
      body.style.paddingRight = previous.bodyPaddingRight;
      body.style.boxSizing = previous.bodyBoxSizing;

      html.style.scrollBehavior = "auto";
      window.scrollTo({ top: scrollY, left: 0, behavior: "auto" });
      html.style.scrollBehavior = previous.htmlScrollBehavior;
    };
  }, [open]);

  // Keep keyboard focus in the dialog throughout the exit sequence.
  useEffect(() => {
    if (!open) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        beginClose();
      }
      if (event.key !== "Tab") return;

      const layer = layerRef.current;
      if (!layer) return;
      const focusable = layer.querySelectorAll<HTMLElement>(
        'a[href], button, input, select, textarea, summary, [tabindex]',
      );
      const stops = Array.from(focusable).filter(
        (element) => element.tabIndex >= 0 &&
          !element.matches(":disabled") &&
          !element.closest("[inert]") &&
          element.getClientRects().length > 0 &&
          getComputedStyle(element).visibility === "visible",
      );
      const focused = document.activeElement;
      const index = stops.findIndex((element) => element === focused);
      if (!layer.contains(focused) || (event.shiftKey ? index === 0 : index === stops.length - 1)) {
        event.preventDefault();
        (event.shiftKey ? stops.at(-1) : stops[0])?.focus();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, beginClose]);

  const contentVisible =
    phase === "entering" || phase === "open" || phase === "exiting";
  const contentInteractive = phase === "entering" || phase === "open";

  return (
    <>
      <div
        aria-hidden="true"
        className="demo-morph-blocker"
        data-open={open ? "true" : "false"}
      />

      <div
        ref={layerRef}
        className="demo-morph-layer"
        data-docked={phase === "closed"}
        data-phase={phase}
        role={open ? "dialog" : undefined}
        aria-modal={open ? true : undefined}
        aria-label={open ? OVERLAYS[kind].title : undefined}
      >
        <div
          ref={dockRef}
          className="demo-dock"
          data-interactive={phase === "closed" ? "true" : "false"}
          aria-hidden={phase === "closed" ? undefined : true}
        >
          <span ref={dockBaseRef} className="demo-dock-base" aria-hidden="true" />
          <span className="demo-dock-highlight" aria-hidden="true" />
          <div className="demo-dock-items">
            <span ref={dockBrandRef} className="demo-dock-brand">
              NOX
            </span>
            <span aria-hidden="true" />
            <span ref={setupSlotRef} className="demo-dock-setup-slot" aria-hidden="true" />
          </div>
        </div>

        <div
          ref={pillShadowRef}
          aria-hidden="true"
          className="demo-morph-pill-shadow"
        />
        <div
          ref={bubbleRef}
          aria-hidden="true"
          className="demo-morph-bubble"
        />

        {/* The content keeps a fixed clip while the shell moves behind it. */}
        <div
          ref={contentRef}
          id="demo-overlay-bubble"
          className="demo-morph-content"
          data-visible={contentVisible ? "true" : "false"}
          data-interactive={contentInteractive ? "true" : "false"}
          aria-hidden={contentVisible ? undefined : true}
          inert={!contentInteractive}
        >
          <div className="demo-morph-panel" data-overlay-panel="demo" hidden={kind !== "demo"}>
            <LiveDemoWorkspace active={open && kind === "demo"} />
          </div>
          <div className="demo-morph-panel" data-overlay-panel="setup" hidden={kind !== "setup"}>
            <SetupGuide />
          </div>
        </div>

        {overlayKinds.map((buttonKind) => {
          const details = OVERLAYS[buttonKind];
          const current = open && buttonKind === kind;
          return (
            <button
              key={buttonKind}
              ref={(button) => { buttonRefs.current[buttonKind] = button; }}
              type="button"
              className="demo-morph-toggle"
              data-kind={buttonKind}
              data-current={current}
              onClick={() => toggle(buttonKind)}
              aria-label={current ? details.closeLabel : details.label}
              aria-expanded={current}
              aria-controls="demo-overlay-bubble"
              inert={open && !current}
            >
              <span className="demo-morph-lens" aria-hidden="true" />
              <span className="demo-morph-chip" aria-hidden="true" />
              <span className="demo-morph-label" aria-hidden="true">
                <span className="demo-morph-label-item demo-morph-lens-label">
                  {buttonKind === "setup" ? (
                    <Terminal size={14} strokeWidth={1.7} />
                  ) : (
                    <Play size={15} strokeWidth={1.5} fill="currentColor" />
                  )}
                  <span>{details.label}</span>
                </span>
                <span className="demo-morph-label-item demo-morph-close-label">
                  <X size={21} strokeWidth={1.65} />
                </span>
              </span>
            </button>
          );
        })}
      </div>
    </>
  );
}
