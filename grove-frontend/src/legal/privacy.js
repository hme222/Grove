// Privacy Policy text. Written from what the app collects today (see docs/launch/audit-2026-12-01.md).
// Every "[TO CONFIRM: ...]" is a fact the code cannot tell us. Resolve each before this goes live, and have a lawyer review it.
export const PRIVACY_UPDATED = 'December 6, 2026';

export const PRIVACY_INTRO = 'FloraGrove helps you look after your plants. This policy says what we collect, why, who else sees it, how long we keep it, and how to delete it. FloraGrove LLC, based in the United States, runs FloraGrove.';

export const PRIVACY_SECTIONS = [
  {
    heading: 'What we collect',
    body: [
      'What you give us:',
      { list: [
        'Your account: email address, a username, a display name if you add one, and your password. We store only a scrambled form of your password (a hash), never the password itself.',
        'Your plants: names, rooms, care notes, care history, reminders, goals and the photos you add, and why you archived a plant if you choose to say.',
        'Your home: the location, light and pet details you choose to enter so care advice fits.',
        'What you share with others: posts, comments, group messages and swap messages, and the plants you choose to list.',
        'An optional phone number, only if you add one for the community pact.',
        'Messages you send us.',
        'Reports you make and people you block, if you use those.',
      ] },
      'What comes with using the app:',
      { list: [
        'Sign-in and security records: the time and IP address of sign-in attempts, and a masked email, kept to spot break-in attempts and abuse.',
        'How the app is used: simple counts of features used and page visits, through our own records and Vercel Web Analytics.',
        'Your device sends standard technical details (browser or phone type) to every website, and we may see them in server records.',
      ] },
      'If you sign in with Google or Apple, they send us your email address, a sign-in id and sometimes your name. We do not receive your Google or Apple password.',
    ],
  },
  {
    heading: 'How we use it',
    body: [
      { list: [
        'To run FloraGrove: show your plants, work out what they need and when, and send the emails and reminders you ask for.',
        'To keep it safe: prevent break-ins, spam and misuse, and enforce our Terms of Use.',
        'To make the app better, using counts and tests of our own features.',
        'To answer you when you write to us.',
      ] },
      'We do not sell your personal information. We do not show ads, and we do not let advertisers track you.',
    ],
  },
  {
    heading: 'Who else sees it',
    body: [
      'Other FloraGrove members see only what you choose to share. Your profile name and picture stay private unless you make your profile public. A plant appears in swaps only when you list it, and your location appears there only if you turn that on.',
      'Companies that help us run the app handle data for us and may use it only to do that job:',
      { list: [
        'MongoDB Atlas stores our database and your photos.',
        'Render runs our servers.',
        'Vercel hosts the website and provides page-visit analytics.',
        'Anthropic provides the AI that powers plant checks (see the next section).',
        'Google and Apple, only if you choose to sign in with them. Google Fonts also loads the text styles on our pages, so Google receives your IP address when a page loads.',
        'Our email delivery provider, which sends confirmation and password emails. [TO CONFIRM: name of the email provider once chosen]',
      ] },
      'We may share information if the law requires it, or to protect people from harm. If FloraGrove LLC is sold or merged, your information may move to the new owner.',
    ],
  },
  {
    heading: 'Plant checks and AI',
    body: [
      'When you use plant identification, a photo check, a diagnosis or care suggestions, we send what you submit to Anthropic: the photo, your answers and plant details such as the name. Anthropic processes it to produce the result and handles it under its own terms and privacy policy at anthropic.com.',
      'AI results can be wrong. See our Terms of Use about relying on them.',
    ],
  },
  {
    heading: 'How long we keep it',
    body: [
      'We keep your account and plants until you delete your account. Sign-in and security records are kept for a limited time. [TO CONFIRM: how many days the security logs are kept]',
      'Deleted data is removed from our live systems straight away. Copies in backups age out on their own schedule. [TO CONFIRM: how long backups are kept; backups are not set up yet]',
      'When a post, comment or message is reported, we keep a copy of what was reported, and email it with the reporter’s note to our support inbox, so we can review it even if it is later changed or deleted. When you delete your account we also delete the reports you made, the reports about you and your blocks.',
      'A few records stay after deletion: a record of admin actions on the service, and security records that hold only account ids.',
    ],
  },
  {
    heading: 'Deleting your account',
    body: [
      'In the app, go to Profile and choose Delete account. You will be asked for your password, or to sign in again with Google or Apple, and then to confirm. We then delete your plants, care history, photos, posts and messages, and your account. It cannot be undone.',
      'When it is done we send a short email to the address on the account, so you know. It has no links. If you did not do it, write to us right away.',
      'If you cannot get into the app, write to us from the email on your account and we will do it for you.',
    ],
  },
  {
    heading: 'Your choices and rights',
    body: [
      'You can see and edit your details in the app, and take your plants and care history with you as text (Profile, then Delete account, then Get my plant notes). You can switch your profile, collection and location sharing on or off. You can turn off reminder types in Notifications.',
      'Depending on where you live, including some US states, you may have the right to ask what we hold about you, to correct it, to get a copy, or to have it deleted. Write to us and we will answer within the time the law sets. We will not treat you worse for asking.',
    ],
  },
  {
    heading: 'Children',
    body: [
      'FloraGrove is not for children under 13, and we do not knowingly collect their information. [TO CONFIRM: the minimum age for the App Store listing, 13 or 18, and whether parents consent for 13 to 17] If you think a child has given us information, write to us and we will delete it.',
    ],
  },
  {
    heading: 'Keeping it safe',
    body: [
      'We use encrypted connections, store passwords only as hashes, and limit sign-in attempts. No service is perfectly secure, so use a password you use nowhere else.',
    ],
  },
  {
    heading: 'Changes to this policy',
    body: [
      'If we change this policy in a way that matters, we will tell you in the app or by email before it takes effect. The date at the top shows when it last changed.',
    ],
  },
];
