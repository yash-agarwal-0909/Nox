import React from "react"
import type { Metadata } from 'next'
import { Geist, Geist_Mono, IBM_Plex_Sans } from 'next/font/google'
import { Courier_Prime } from 'next/font/google'
import { Analytics } from '@vercel/analytics/next'
import './globals.css'

const _geist = Geist({ subsets: ["latin"] });
const _geistMono = Geist_Mono({ subsets: ["latin"] });
const _courierPrime = Courier_Prime({ weight: ["400", "700"], subsets: ["latin"] });
const _ibmPlexSans = IBM_Plex_Sans({ weight: ["300", "400", "500", "600"], subsets: ["latin"] });

export const metadata: Metadata = {
  title: 'NOX — Autonomous AI Agents at Scale',
  description: 'Deploy autonomous AI agents that think, act, and execute across any workflow. Connect 200+ integrations, run agents in parallel, and ship faster with the NOX platform.',
  keywords: ['AI agents', 'autonomous agents', 'LLM orchestration', 'AI automation', 'multi-agent platform'],
  authors: [{ name: 'NOX' }],
  openGraph: {
    title: 'NOX — Autonomous AI Agents at Scale',
    description: 'Deploy autonomous AI agents that think, act, and execute across any workflow.',
    type: 'website',
    url: 'https://agentic.ai',
    siteName: 'NOX',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'NOX — Autonomous AI Agents at Scale',
    description: 'Deploy autonomous AI agents that think, act, and execute across any workflow.',
  },
  icons: {
    icon: { url: '/logo-readme.png', type: 'image/png', sizes: '480x480' },
    apple: '/logo-readme.png',
  },
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en">
      <body className={`font-sans antialiased`}>
        {children}
        {process.env.VERCEL === '1' && <Analytics />}
      </body>
    </html>
  )
}
