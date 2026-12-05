import { one, type SearchParams } from "@/lib/params";
import ProductView from "./ProductView";

export const metadata = { title: "Produto" };

export default async function Page({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  return <ProductView productKey={one(sp.key) ?? ""} m={one(sp.m)} />;
}
