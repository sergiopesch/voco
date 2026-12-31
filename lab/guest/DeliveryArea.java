// DeliveryArea.java LOG: a Java Swing window with one text area, as the editors of many development tools have. Its whole text is kept in
// LOG.txt. Run with: java DeliveryArea.java LOG
import java.awt.Font;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import javax.swing.*;
import javax.swing.event.*;

public class DeliveryArea {
    public static void main(String[] args) {
        SwingUtilities.invokeLater(() -> {
            JFrame frame = new JFrame("lab java"); JTextArea area = new JTextArea(); area.setLineWrap(true); area.setFont(new Font(Font.DIALOG, Font.PLAIN, 16));
            area.getDocument().addDocumentListener(new DocumentListener() {
                void save() {
                    try {
                        Path next = Paths.get(args[0] + ".txt.tmp"); Files.write(next, area.getText().getBytes(StandardCharsets.UTF_8));
                        Files.move(next, Paths.get(args[0] + ".txt"), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
                    } catch (IOException e) { e.printStackTrace(); }
                }
                public void insertUpdate(DocumentEvent e) { save(); }
                public void removeUpdate(DocumentEvent e) { save(); }
                public void changedUpdate(DocumentEvent e) { }
            });
            frame.add(new JScrollPane(area)); frame.setSize(900, 600); frame.setExtendedState(JFrame.MAXIMIZED_BOTH); frame.setDefaultCloseOperation(JFrame.EXIT_ON_CLOSE);
            frame.setVisible(true); area.requestFocusInWindow();
            try { Files.write(Paths.get(args[0]), "ready".getBytes(StandardCharsets.UTF_8)); } catch (IOException e) { e.printStackTrace(); }
        });
    }
}
