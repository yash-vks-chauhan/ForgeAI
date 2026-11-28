export function caseTarget(section, caseId) {
  return `${section}-case-${caseId}`
}

function revisionReviewTarget(job) {
  const revision = job.revision
  const hoursCheck = revision.schedule_verification_failures?.[0]
  if (hoursCheck) return caseTarget('schedule', hoursCheck.case_id)

  const sourceCheck = revision.new_evidence_checks?.find((check) => check.outcome !== 'pass')
  if (sourceCheck) return caseTarget('source', sourceCheck.case_id)

  const caseId = revision.regressions?.[0] ?? revision.newly_unscored?.[0]
  if (!caseId) return 'revision-heading'
  if (job.report?.remaining_failures?.some((failure) => failure.case_id === caseId)) {
    return caseTarget('replay', caseId)
  }
  if (job.report?.partial_evaluation?.failures?.some((failure) => failure.case_id === caseId)) {
    return caseTarget('partial', caseId)
  }
  return caseTarget('revision', caseId)
}

export function nextRunAction(job, { isCurrent, approved }) {
  if (job.status !== 'completed') return null

  if (job.revision && !isCurrent && !approved) {
    const target = job.revision.approval_eligible ? 'revision-heading' : revisionReviewTarget(job)
    return {
      label: target === 'revision-heading' ? 'Review revision' : 'Review failed check',
      target,
    }
  }

  const gaps = job.document_readiness?.topic_gaps?.length
  if (gaps && isCurrent && job.can_revise) {
    return { label: 'Update sources', target: 'revision-source-files' }
  }

  if (job.report?.score?.quality_pass === false) {
    const failure = job.report.remaining_failures?.[0]
    if (failure) return { label: 'Review failed check', target: caseTarget('replay', failure.case_id) }
  }

  if (job.has_agent) return { label: 'Try your agent' }
  if (gaps) return { label: 'Review missing evidence', target: 'readiness-heading' }
  if (job.report?.partial_evaluation || job.report?.error) {
    return { label: 'Review build results', target: 'results-heading' }
  }
  return null
}
