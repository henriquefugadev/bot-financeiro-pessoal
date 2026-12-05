import { one, type SearchParams } from "@/lib/params";
import ConsumoView from "./ConsumoView";

export const metadata = { title: "Consumo" };

export default async function Page({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  return <ConsumoView p={one(sp.p)} d={one(sp.d)} />;
}
