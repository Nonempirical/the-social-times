// Profile picture cached by the fetcher; hidden while there is none yet.
export default function Avatar({ username }) {
  return <img className="ava" src={`/media/${username}/_avatar.jpg`} alt="" onError={(e) => { e.target.style.display = 'none' }} />
}
