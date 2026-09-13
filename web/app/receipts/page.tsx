'use client'

import ReceiptList from '@/components/ReceiptList'
import Navbar from '@/components/Navbar'

export default function ReceiptsPage() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <Navbar />
      <main className="max-w-6xl mx-auto px-4 py-8 md:px-6 lg:px-8">
        <ReceiptList />
      </main>
    </div>
  )
}
