export default function Navbar() {
  return (
    <nav className="flex gap-1 bg-gray-100 dark:bg-gray-800 rounded-xl p-1">
      <a href="/" className="px-4 py-2 rounded-lg text-sm font-medium bg-white dark:bg-gray-700 shadow-sm">Home</a>
      <a href="/receipts" className="px-4 py-2 rounded-lg text-sm font-medium text-gray-600 dark:text-gray-300 hover:bg-white dark:hover:bg-gray-700">Notas</a>
      <button disabled className="px-4 py-2 rounded-lg text-sm font-medium text-gray-400 dark:text-gray-500 cursor-not-allowed">Ações</button>
    </nav>
  )
}
