// React の外で組み立てた要素を配置する入れ物。`create` が変わるたびに作り直し、片付ける
import { useDrawnNode, type CreateNode } from "@/shared/hooks/use-drawn-node";

type DomHostProps = { create: CreateNode; className?: string };

export const DomHost = ({ create, className }: DomHostProps) => {
  const host = useDrawnNode(create);
  return <div ref={host} className={className} />;
};
