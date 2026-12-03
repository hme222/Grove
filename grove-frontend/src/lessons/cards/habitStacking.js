// Lesson cards for "Habit stacking". The text is used exactly as written; colors are design tokens.
import { Coffee, Link as LinkIcon, Cat, Bell, Repeat } from "lucide-react";

export const CARDS = [
  {
    n: 1,
    header: "Card 1 of 5",
    eyebrow: "Make it easy to remember",
    headline: "Don\u2019t rely on memory.",
    body:
      "A plant check is easier to keep up when it rides along with something you already do. <mark>Stack</mark> it onto a moment that is already part of your week.",
    cta: "I\u2019m ready to stack",
    icon: Repeat,
    accent: "from-grove-lime/15 via-grove-lime/10 to-grove-lime/10",
    ring: "text-grove-sprout",
    chip: "bg-grove-lime/15 text-grove-sprout",
  },
  {
    n: 2,
    header: "Card 2 of 5",
    eyebrow: "The routine recipe",
    headline: "The habit-stack formula.",
    body:
      "Use this one line as your template, and say it out loud once so it sounds like yours: <mark>&ldquo;After I [something I already do], I will [check my plants].&rdquo;</mark>",
    cta: "Got the recipe",
    icon: LinkIcon,
    accent: "from-grove-lime/15 via-grove-lime/10 to-grove-lime/10",
    ring: "text-grove-sprout",
    chip: "bg-grove-sprout/15 text-grove-sprout",
  },
  {
    n: 3,
    header: "Card 3 of 5",
    eyebrow: "Pick a day you have time",
    headline: "Sunday \u2192 every plant.",
    body:
      "&ldquo;After my Sunday morning coffee, I will walk past my plants and look at each one.&rdquo; Choose a day when you have <mark>free time</mark>, so the check never feels squeezed in. A quick look is enough. If the soil is dry, water it. If not, you are done.",
    cta: "Love this one",
    icon: Coffee,
    accent: "from-grove-lime/15 via-grove-lime/10 to-grove-lime/10",
    ring: "text-grove-sprout",
    chip: "bg-grove-sprout/15 text-grove-sprout",
  },
  {
    n: 4,
    header: "Card 4 of 5",
    eyebrow: "The furry friend",
    headline: "Cat bowl \u2192 desk plant.",
    body:
      "&ldquo;Right after I feed my cat (like Luna, who keeps things grounded), I will touch the soil of my desk plant.&rdquo; Two little rituals, one shared moment. Push a finger in to the first knuckle in a small pot, or the second in a pot 6 in (15 cm) or bigger, and water only if it&rsquo;s dry. Desert succulents and cacti (aloe, jade, echeveria, opuntia) want the whole pot dry. Rainforest cacti such as Christmas cactus want it lightly moist. A finger cannot test a whole pot, so lift it: a light pot is a dry pot.",
    cta: "This one too",
    icon: Cat,
    accent: "from-grove-lime/15 via-grove-lime/10 to-grove-lime/10",
    ring: "text-grove-sprout",
    chip: "bg-grove-sprout/15 text-grove-sprout",
  },
  {
    n: 5,
    header: "Card 5 of 5",
    eyebrow: "Start small",
    headline: "Pick your moment.",
    body:
      "Choose one moment you already have, like Sunday morning or feeding the cat. Start with one plant if that is easier, then add the rest. <mark>If you miss your moment, check when you remember and carry on.</mark> No guilt, and no double work.",
    cta: "Create My Habit Reminder",
    icon: Bell,
    accent: "from-grove-lime/15 via-grove-lime/10 to-grove-lime/10",
    ring: "text-grove-sprout",
    chip: "bg-grove-lime/15 text-grove-sprout",
    interactive: true,
  },
];
