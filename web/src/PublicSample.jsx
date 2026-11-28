import React, { useState } from 'react'
import { publicSamples } from './public-samples.js'

export function PublicSample() {
  const [sampleId, setSampleId] = useState('paperbridge')
  const [selectedCases, setSelectedCases] = useState({})
  const sample = publicSamples[sampleId]
  const activeCase = sample.cases.find(({ id }) => id === selectedCases[sampleId]) ?? sample.cases[0]

  return (
    <section aria-labelledby="sample-heading">
      <h2 id="sample-heading">Try a sample</h2>
      <p>Explore example answers and their sources. These examples use fictional documents.</p>
      <nav className="agent-views" aria-label="Sample agents">
        {Object.entries(publicSamples).map(([id, scenario]) => (
          <button key={id} type="button" aria-current={id === sampleId ? 'true' : undefined} onClick={() => setSampleId(id)}>
            {scenario.title}
          </button>
        ))}
      </nav>
      <div className="suggested-questions">
        <h3 id="sample-cases-heading">{sample.title}</h3>
        <p>{sample.instruction}</p>
        <ul aria-labelledby="sample-cases-heading">
          {sample.cases.map(({ id, label }) => (
            <li key={id}>
              <button
                type="button"
                aria-pressed={id === activeCase.id}
                onClick={() => setSelectedCases((previous) => ({ ...previous, [sampleId]: id }))}
              >
                {label}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div aria-live="polite">
        <h3>{activeCase.label}</h3>
        <p>{activeCase.reply}</p>
        {activeCase.followUp && <p>{activeCase.followUp}</p>}
      </div>
      {activeCase.sources.length > 0 && (
        <ul aria-label="Sample sources">
          {activeCase.sources.map(({ file, location, excerpt }) => (
            <li key={`${file}:${location}`}>
              <details>
                <summary>{file}, {location}</summary>
                <blockquote>{excerpt}</blockquote>
              </details>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
