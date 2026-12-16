// The choices under "What to print". The keys are used by the server (ranking.py, topics.py).
export const CONTENT = [
  ['photos', 'Photos'],
  ['text_posts', 'Text-only posts'],
  ['shared', 'Shared images & memes'],
  ['sponsored', 'Sponsored posts & ads'],
]
// "Most important to me": one choice can cover several of the AI's topics (topics.py), joined with +.
export const IMPORTANCE = [
  ['life_events', 'Life events'],
  ['everyday', 'Everyday moments'],
  ['holiday_updates', 'Travel & holidays'],
  ['news+local+events', 'News & events'],
  ['hobbies+sports', 'Hobbies & sports'],
  ['tips', 'Tips & how-tos'],
]
