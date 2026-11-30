package dev.hlauncher.mirror;

public final class RadioGestureReplay {
    private static void check(boolean condition, String message) { if (!condition) throw new AssertionError(message); }
    private static byte[] frame(int a, int x, int y, int b, int u, int v) {
        return HondaSession.bytes(0,0,0,2,a,x>>8,x,y>>8,y,b,u>>8,u,v>>8,v);
    }
    public static void main(String[] args) {
        RadioGesture input = new RadioGesture();
        check(input.feed(frame(2,1000,1000,0,0,0),0) == null && input.idle(), "orphan move became tap");
        check(input.feed(frame(1,10000,16000,1,22000,16000),100) == null, "pinch ended at down");
        input.feed(frame(2,5000,16000,2,27000,16000),200);
        check(input.feed(frame(255,0,0,2,28000,16000),300) == null, "pinch ended when first finger lifted");
        RadioGesture.Result pinch = input.feed(new byte[]{0,0,0,0},400);
        check(pinch != null && pinch.contacts.size() == 2, "two slots not retained");
        check(pinch.contacts.get(0).points.size() == 2 && pinch.contacts.get(1).points.size() == 3, "pinch trajectories lost");
        check(pinch.contacts.get(0).end == 200 && pinch.contacts.get(1).end == 300, "independent up times lost");
        check(input.feed(frame(2,5000,5000,0,0,0),500) == null && input.idle(), "tail became a new tap");
        input.feed(frame(1,1000,1000,0,0,0),1000);
        input.feed(frame(2,2000,2000,1,15000,15000),1100);
        RadioGesture.Result stagger = input.feed(new byte[]{0,0,0,0},1300);
        check(stagger.contacts.get(1).start == 100, "second finger start not preserved");
        input.feed(frame(0,0,0,1,1000,1000),2000);
        RadioGesture.Result slotTwo = input.feed(new byte[]{0,0,0,0},2100);
        check(slotTwo.contacts.size() == 1 && slotTwo.contacts.get(0).slot == 1, "slot two tap lost");
        check(!RadioGesture.valid(frame(3,0,0,0,0,0)), "unknown action accepted");
        check(!RadioGesture.valid(frame(1,40000,0,0,0,0)), "out of range active coordinate accepted");
        input.feed(frame(1,100,100,0,0,0),3000); input.clear();
        check(input.feed(new byte[]{0,0,0,0},3100) == null, "cancelled gesture replayed");
        System.out.println("PASS: Honda two-slot pinch paths, staggered contacts, independent release, orphan/cancel rejection");
    }
}
