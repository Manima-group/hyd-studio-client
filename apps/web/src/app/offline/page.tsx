export const dynamic = "force-static";

export default function Offline() {
  return (
    <main className="grid min-h-dvh place-items-center p-6 text-center">
      <div className="panel max-w-sm">
        <h1 className="text-lg font-bold">Offline · ఆఫ్‌లైన్ · ऑफ़लाइन</h1>
        <p className="muted mt-2">
          You are offline. Saved drafts will be sent when the connection returns. · కనెక్షన్ వచ్చినప్పుడు డ్రాఫ్ట్‌లు పంపబడతాయి. ·
          कनेक्शन लौटने पर ड्राफ़्ट भेजे जाएंगे।
        </p>
      </div>
    </main>
  );
}
