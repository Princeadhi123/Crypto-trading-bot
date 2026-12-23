import React, { useEffect, useRef } from 'react'
import { PageHeader } from '../components/ui'
import { mount } from '../architecture'

const COLORS = {
  '--arch-ink': '#f1f5f9', '--arch-soft': '#94a3b8', '--arch-box': '#111827', '--arch-zone': '#0c1018', '--arch-group': '#172033',
  '--arch-line': '#334155', '--arch-flow': '#34d399', '--arch-onflow': '#04130d', '--arch-pick': '#1e2b40',
}

export default function Architecture() {
  const picture = useRef(null)
  useEffect(() => mount(picture.current), [])

  return (
    <div className="p-4 md:p-6 max-w-[1240px]">
      <PageHeader title="Architecture" subtitle="How the bot works, from the prices to your trades" />
      <div ref={picture} style={COLORS} />
    </div>
  )
}
