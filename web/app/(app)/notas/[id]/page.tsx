import ReceiptDetailView from "./ReceiptDetailView";

export const metadata = { title: "Nota fiscal" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <ReceiptDetailView id={(await params).id} />;
}
