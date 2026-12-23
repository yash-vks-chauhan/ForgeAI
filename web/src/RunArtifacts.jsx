export function RunArtifacts({ label, value, versionNumber }) {
  return <>
    <h3>{label}</h3>
    <p className="detail-lead">JSON{versionNumber && ' · Version ' + versionNumber}</p>
    <pre role="region" tabIndex={0} aria-label={label + ' JSON'}>{JSON.stringify(value, null, 2)}</pre>
  </>
}
