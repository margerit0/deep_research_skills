// Public, synthetic examples. They contain no provider or personal-store input.
export const gapPrivateText = 'PRIVATE_GAP_PROMPT_BODY_USER_ANSWER'
export const gapUrls = {
  table: 'https://compare.example.invalid/capabilities',
  guide: 'https://docs.example.invalid/integration',
  firstList: 'https://docs.example.invalid/native-a?edition=3',
  secondList: 'https://compare.example.invalid/native-b?edition=3',
  booking: 'https://venues.example.invalid/group-terms',
  quoteA: 'https://venues.example.invalid/quote-a',
  quoteB: 'https://venues.example.invalid/quote-b',
  entry: 'https://venues.example.invalid/accessibility',
}
export type GapExample =
  | 'scope_difference'
  | 'conflicting_evidence'
  | 'without_subject'
  | 'pending'
  | 'venue'
  | 'legacy'
  | 'resolved'

export function gapCoverage(researchId: string, example: GapExample = 'scope_difference') {
  const conflicting = example === 'conflicting_evidence'
  const resolved = example === 'resolved'
  const pending = example === 'pending'
  const sources = conflicting
    ? [gapUrls.firstList, gapUrls.secondList]
    : [gapUrls.table, gapUrls.guide]
  const directions =
    example === 'venue'
      ? [
          {
            id: 'booking',
            text: '预约规则',
            dimension: '预约规则',
            status: 'limited' as const,
            urls: [gapUrls.booking],
          },
          {
            id: 'fees',
            text: '费用比较',
            dimension: '费用比较',
            status: 'limited' as const,
            urls: [gapUrls.quoteA, gapUrls.quoteB],
          },
          {
            id: 'entry',
            text: '无障碍入口',
            dimension: '无障碍入口',
            status: 'pending' as const,
            urls: [gapUrls.entry],
          },
        ]
      : [
          {
            id: 'orchestration',
            text: '代理编排对比',
            dimension: '代理编排',
            status: resolved
              ? ('confirmed' as const)
              : pending
                ? ('pending' as const)
                : ('limited' as const),
            urls: sources,
          },
        ]
  const items: {
    direction_id: string
    object_id: string
    object_label: string
    dimension: string
    kind: string
    focus?: string
    subject?: string
    evidence: { role: string; url: string; private_quote?: string }[]
    reason?: string
  }[] =
    example === 'venue'
      ? [
          {
            direction_id: 'booking',
            object_id: 'object-b',
            object_label: '场馆乙',
            dimension: '预约规则',
            kind: 'required_page_partial',
            focus: 'necessary_condition',
            subject: 'group_booking',
            evidence: [{ role: 'required_page', url: gapUrls.booking }],
          },
          {
            direction_id: 'fees',
            object_id: 'object-b',
            object_label: '场馆乙',
            dimension: '费用比较',
            kind: 'missing_condition',
            focus: 'comparable_benchmark',
            subject: 'fees',
            evidence: [
              { role: 'quote', url: gapUrls.quoteA },
              { role: 'quote', url: gapUrls.quoteB },
            ],
          },
          {
            direction_id: 'entry',
            object_id: 'object-b',
            object_label: '场馆乙',
            dimension: '无障碍入口',
            kind: 'pending',
            focus: 'time_scope',
            subject: 'accessibility',
            evidence: [{ role: 'official_document', url: gapUrls.entry }],
          },
        ]
      : resolved
        ? []
        : [
            {
              direction_id: 'orchestration',
              object_id: 'object-b',
              object_label: 'Orca',
              dimension: '代理编排',
              kind: pending ? 'pending' : conflicting ? 'conflicting_evidence' : 'scope_difference',
              focus: 'native_capability',
              ...(example !== 'without_subject' ? { subject: 'subagent' } : {}),
              evidence: pending
                ? []
                : sources.map((url, index) => ({
                    role: conflicting
                      ? 'native_feature_list'
                      : index === 0
                        ? 'capability_table'
                        : 'integration_guide',
                    url,
                    private_quote: gapPrivateText,
                  })),
              reason: gapPrivateText,
            },
          ]
  return {
    version: 1,
    details_version: 1,
    research_id: researchId,
    complete: resolved,
    source_count: 43,
    settled_round: resolved ? 4 : 3,
    observation_count: resolved ? 7 : 6,
    directions: directions.map((direction) => ({
      id: direction.id,
      text: direction.text,
      status: direction.status,
      confirmed: direction.status === 'confirmed',
      object_ids: ['object-a', 'object-b'],
      object_labels: {
        'object-a': example === 'venue' ? '场馆甲' : '工具甲',
        'object-b': example === 'venue' ? '场馆乙' : 'Orca',
      },
      object_source_urls: {
        'object-a': direction.urls,
        'object-b': direction.urls,
      },
      dimensions: [direction.dimension],
      source_urls: direction.urls,
      gaps: [],
      conflicts: direction.status === 'limited' ? ['已有未消解事项'] : [],
      judgments: [gapPrivateText],
    })),
    required_pages_missing: [],
    ...(example !== 'legacy'
      ? { explanation: { version: 1, items, observations: gapPrivateText } }
      : {}),
    observations: [{ prompt: gapPrivateText, task_reply: gapPrivateText }],
  }
}
