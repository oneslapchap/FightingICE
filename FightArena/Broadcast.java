import core.Game;
import gamescene.Play;
import manager.DisplayManager;
import manager.GraphicManager;
import setting.GameSetting;
import javax.imageio.ImageIO;
import javax.imageio.ImageWriter;
import javax.imageio.ImageWriteParam;
import javax.imageio.stream.MemoryCacheImageOutputStream;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import java.lang.reflect.Field;
import java.nio.file.*;
import java.util.concurrent.locks.LockSupport;

/** Live viewer adapter for the locally installed FightingICE 7.1 engine. */
class Broadcast extends Game {
    private static final int WIDTH = GameSetting.STAGE_WIDTH;
    private static final int HEIGHT = GameSetting.STAGE_HEIGHT;
    private static final int VIEW_HEIGHT = HEIGHT + 96;
    private final Path preview = Path.of(System.getenv("CUP_PREVIEW"));
    private final ImageWriter writer = ImageIO.getImageWritersByFormatName("jpeg").next();
    private final ImageWriteParam params = writer.getDefaultWriteParam();
    private final ByteArrayOutputStream bytes = new ByteArrayOutputStream(300000);
    private final boolean pace = !"no".equals(System.getenv("CUP_PACE"));
    private int tick;
    private long next;
    private boolean prepared;

    Broadcast() {
        ImageIO.setUseCache(false);
        params.setCompressionMode(ImageWriteParam.MODE_EXPLICIT);
        params.setCompressionQuality(0.94f);
    }

    private void prepareView() {
        GraphicManager gm = GraphicManager.getInstance();
        if (gm.getBackgroundImage().isEmpty()) return;
        // The 7.1 renderer clips sprites at y=640, the same height as the floor.
        // resetScreen() uses the previous buffer's dimensions. Extend just this
        // in-memory surface before drawing, keeping all world coordinates intact.
        try {
            Field screen = GraphicManager.class.getDeclaredField("screen");
            screen.setAccessible(true);
            screen.set(gm, new BufferedImage(WIDTH, VIEW_HEIGHT, BufferedImage.TYPE_INT_RGB));
            gm.resetScreen();
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("The viewer needs the installed 7.1 renderer.", e);
        }
        // Keep the installed backdrop, extending the floor in memory only.
        var backdrop = gm.getBackgroundImage().get(0);
        BufferedImage source = backdrop.getBufferedImage();
        BufferedImage scene = new BufferedImage(WIDTH, VIEW_HEIGHT, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = scene.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
        int floor = HEIGHT - 68;
        g.drawImage(source,0,0,WIDTH,floor,0,0,WIDTH,floor,null);
        g.drawImage(source,0,floor,WIDTH,VIEW_HEIGHT,0,floor,WIDTH,HEIGHT,null);
        g.setPaint(new GradientPaint(0,HEIGHT-6,new Color(3,8,18,0),0,VIEW_HEIGHT,new Color(3,8,18,218)));
        g.fillRect(0,HEIGHT-6,WIDTH,VIEW_HEIGHT-HEIGHT+6);
        g.dispose();
        backdrop.setBufferedImage(scene);
        prepared = true;
        System.out.println("Live camera ready " + WIDTH + "x" + VIEW_HEIGHT);
    }

    private void displayFrame() throws IOException {
        var current = GraphicManager.getInstance().getScreenImage();
        if (current.getHeight()!=VIEW_HEIGHT) throw new IOException("Unexpected FightingICE render height");
        bytes.reset();
        try (var stream = new MemoryCacheImageOutputStream(bytes)) {
            writer.setOutput(stream);
            writer.write(null, new javax.imageio.IIOImage(current,null,null), params);
        }
        Path pending = preview.resolveSibling(".next.jpg");
        try (var output = Files.newOutputStream(pending)) {bytes.writeTo(output);}
        Files.move(pending,preview,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
    }

    @Override public void update() {
        super.update();
        if (!(currentGameScene instanceof Play)) return;
        if (!prepared) prepareView();
        int playable = tick++ - GameSetting.BREAKTIME_FRAME_NUMBER - 1;
        if (playable<0 || playable>=GameSetting.ROUND_FRAME_NUMBER) return;
        if (!prepared) throw new IllegalStateException("FightingICE stage could not be loaded.");
        try {
            // Publish one replaceable preview. Never create a video or frame history.
            if (playable % 2 == 0) displayFrame();
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
        if (pace) {
            long now=System.nanoTime();
            if (next>now) LockSupport.parkNanos(next-now);
            next=Math.max(next,now)+16666667L;
        }
    }

    public static void main(String[] args) {
        Broadcast game = new Broadcast();
        game.setOptions(args);
        new DisplayManager().start(game);
    }
}
