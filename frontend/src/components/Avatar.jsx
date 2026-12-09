// Profile picture cached by the fetcher (a signed link from the API); nothing while there is none yet.
export default function Avatar({ src }) {
  if (!src) return null
  return <img className="ava" src={src} alt="" onError={(e) => { e.target.style.display = 'none' }} />
}
