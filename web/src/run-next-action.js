export function caseTarget(section, caseId) {
  return `${section}-case-${caseId}`
}

export function runDetailView(target) {
  return /^(readiness-heading|revision-heading|revision-source-files|(?:revision|source|schedule)-case-)/.test(target)
    ? 'sources' : 'overview'
}

export function runSummary(job, { approved, isCurrent }) {
  const status = job.run_status ?? job.report?.status
  if (status === 'insufficient_evidence') return 'Source evidence needed'
  if (status === 'cancelled') return 'Build cancelled'
  if (status === 'incomplete' || job.revision?.status === 'incomplete' || job.report?.partial_evaluation) {
    return 'Evaluation incomplete'
  }
  if (!job.has_agent) return 'Build needs review'
  if (job.revision) {
    if (approved) return isCurrent ? 'Current source revision' : 'Previously approved revision'
    return job.revision.approval_eligible ? 'Draft ready for review' : 'Draft revision needs review'
  }
  if (!job.report?.score) return 'Evaluation unavailable'
  if (job.report?.score?.quality_pass === false) return 'Evaluation needs review'
  if (job.document_readiness?.topic_gaps?.length) return 'Source coverage needs review'
  return 'Agent ready to test'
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
    return { label: 'Review source coverage', target: 'readiness-heading' }
  }

  if (!job.revision && job.report?.score?.quality_pass === false) {
    const failure = job.report.remaining_failures?.[0]
    if (failure) return { label: 'Review failed check', target: caseTarget('replay', failure.case_id) }
  }

  if (gaps) return { label: 'Review missing evidence', target: 'readiness-heading' }
  if (job.has_agent) return { label: 'Try your agent' }
  if (job.report?.partial_evaluation || job.report?.error) {
    return { label: 'Review build results', target: 'results-heading' }
  }
  return null
}
