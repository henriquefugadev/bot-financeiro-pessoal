import { one, type SearchParams } from "@/lib/params";
import ReceiptsView from "./ReceiptsView";

export const metadata = { title: "Notas" };

export default async function Page({ searchParams }: { searchParams: SearchParams }) {
  return <ReceiptsView m={one((await searchParams).m)} />;
}
