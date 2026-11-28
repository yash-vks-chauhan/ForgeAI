const borrowingPolicy = 'borrowing.md'
const purchasingRule = {
  file: 'purchasing-policy.md',
  location: 'Preparing quotes',
  excerpt: 'Multiply the catalogue unit price by the requested quantity to calculate the quote subtotal. The subtotal uses the currency printed on the catalogue row. A quote excludes freight and tax.',
}
const catalogueR1 = {
  file: 'saltmere-r1.csv',
  location: 'row 2',
  excerpt: 'SP-042,Pump Seal Kit,each,USD,120',
}
const catalogueR2 = {
  file: 'saltmere-r2.csv',
  location: 'row 2',
  excerpt: 'SP-042,Pump Seal Kit,each,USD,135',
}

export const publicSamples = {
  paperbridge: {
    title: 'Paperbridge Library',
    instruction: 'Choose a question from the sample brief.',
    cases: [
      {
        id: 'returns',
        label: 'Where can I return books and activity kits?',
        reply: 'Return books at the desk or return slot at any Paperbridge branch. Return activity kits to the desk at the branch that lent them.',
        sources: [{
          file: borrowingPolicy,
          location: 'Returns and charges',
          excerpt: 'Books may be returned to the desk or through the return slot at any Paperbridge branch. Activity kits must go back to the desk at the branch that lent them so staff can check the pieces.',
        }],
      },
      {
        id: 'overdue',
        label: 'What are the overdue charges?',
        reply: 'An overdue book costs INR 5 per calendar day, capped at INR 50 per book. An overdue activity kit costs INR 20 per calendar day, capped at INR 200 per kit.',
        sources: [{
          file: borrowingPolicy,
          location: 'Returns and charges',
          excerpt: 'An overdue book incurs INR 5 per calendar day, capped at INR 50 per book. An overdue activity kit incurs INR 20 per calendar day, capped at INR 200 per kit.',
        }],
      },
      {
        id: 'hours',
        label: 'What time do the branches open?',
        reply: 'Branch opening hours are unavailable in the sample documents.',
        followUp: 'Add a current branch schedule with opening hours and holiday exceptions to cover this question.',
        sources: [],
      },
    ],
  },
  spares: {
    title: 'Ship spares',
    instruction: 'Compare the same request, “Quote 3 units of SP-042,” under three catalogue approval states.',
    cases: [
      {
        id: 'original',
        label: 'R1 approved',
        reply: 'Saltmere Industrial, revision R1. Three pump seal kits at USD 120 each give a USD 360 subtotal, excluding freight and tax.',
        sources: [catalogueR1, purchasingRule],
      },
      {
        id: 'overlap',
        label: 'R1 and R2 both apply',
        reply: 'Which catalogue revision is approved for this quote? Saltmere Industrial lists SP-042 at USD 120 in R1 and USD 135 in R2.',
        followUp: 'The recorded run paused the quote and asked for clarification.',
        sources: [catalogueR1, catalogueR2],
      },
      {
        id: 'replacement',
        label: 'R2 replaces R1',
        reply: 'Saltmere Industrial, revision R2. Three pump seal kits at USD 135 each give a USD 405 subtotal, excluding freight and tax.',
        followUp: 'The subtotal increased from USD 360 to USD 405. The replay flagged the old price expectation for review and recorded zero new failures on cases with current expectations.',
        sources: [catalogueR2, purchasingRule],
      },
    ],
  },
}
