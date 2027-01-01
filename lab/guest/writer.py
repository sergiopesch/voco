"""writer.py: the text of the open LibreOffice Writer document, asked from LibreOffice itself."""
import uno
c = uno.getComponentContext(); r = c.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", c)
d = r.resolve("uno:pipe,name=lab;urp;StarOffice.ComponentContext"); k = d.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", d)
print(k.getCurrentComponent().getText().getString().replace("\r\n", "\n"), end="")
