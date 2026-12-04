export const DEPARTMENTS = [
  { key: 'general', label: 'General' },
  { key: 'engineering', label: 'Engineering' },
  { key: 'hr', label: 'HR' },
  { key: 'finance', label: 'Finance' },
];

export const ROLE_LABEL = { employee: 'Employee', hr: 'HR', finance: 'Finance', admin: 'Admin' };
export const TENANT_LABEL = { acme: 'Acme', globex: 'Globex' };

// [question, outside your clearance?]  The restricted ones demonstrate the permission boundary.
export const EXAMPLES = {
  employee: [
    ['How many days of paid time off do I get?', false],
    ['Can I deploy to production on a Friday?', false],
    ["What is the CEO's base salary?", true],
  ],
  hr: [
    ['What is the salary range for level L4 engineers?', false],
    ['How often do performance reviews happen?', false],
    ['What is the Q3 cloud spending cap?', true],
  ],
  finance: [
    ['What is the cloud spending cap for Q3?', false],
    ['When does a vendor contract need CFO approval?', false],
    ['How much severance do people get when terminated?', true],
  ],
  admin: [
    ['How much severance is paid per year of service?', false],
    ['What is the cloud spending cap for Q3?', false],
    ['Can I deploy to production on a Friday?', false],
  ],
};

export const DEMO_ACCOUNTS = [
  ['alice@acme.test', 'Alice', 'Acme employee'],
  ['hannah@acme.test', 'Hannah', 'Acme HR'],
  ['felix@acme.test', 'Felix', 'Acme finance'],
  ['ada@acme.test', 'Ada', 'Acme admin'],
  ['gary@globex.test', 'Gary', 'Globex employee'],
];
export const DEMO_PASSWORD = 'demo-pass-2027';
