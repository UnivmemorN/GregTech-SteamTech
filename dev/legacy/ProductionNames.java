import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;
import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;

/**
 * Converts the mixed MCP/SRG GregTech artifact to production names, preserving its mod-facing API.
 */
public class ProductionNames {
  record Info(List<String> parents, Set<String> methods, Set<String> fields, boolean mod) {}

  static final Map<String, Info> classes = new HashMap<>();
  static final Map<String, String> notch = new HashMap<>(),
      methods = new HashMap<>(),
      fields = new HashMap<>();
  static final Map<String, Set<String>> reverse = new HashMap<>();
  static PrintWriter changes;

  static String key(String owner, String name, String desc) {
    return owner + "/" + name + desc;
  }

  static void mappings(Path notchFile, Path mcpFile) throws Exception {
    for (String line : Files.readAllLines(notchFile)) {
      String[] s = line.split(" ");
      if (s[0].equals("CL:")) notch.put(s[1], s[2]);
    }
    for (String line : Files.readAllLines(mcpFile)) {
      String[] s = line.split(" ");
      if (s[0].equals("MD:")) {
        String a = s[1].substring(s[1].lastIndexOf('/') + 1),
            b = s[3].substring(s[3].lastIndexOf('/') + 1);
        if (b.startsWith("func_") && !a.equals(b)) {
          methods.put(s[1] + s[2], b);
          reverse.computeIfAbsent(b + s[2], k -> new TreeSet<>()).add(a);
        }
      }
      if (s[0].equals("FD:")) {
        String a = s[1].substring(s[1].lastIndexOf('/') + 1),
            b = s[2].substring(s[2].lastIndexOf('/') + 1);
        if (b.startsWith("field_") && !a.equals(b)) fields.put(s[1], b);
      }
    }
  }

  static void load(Path file, boolean obf, boolean mod) throws Exception {
    try (ZipFile z = new ZipFile(file.toFile())) {
      for (ZipEntry e : Collections.list(z.entries())) {
        if (!e.getName().endsWith(".class")) continue;
        ClassNode n = new ClassNode();
        new ClassReader(z.getInputStream(e))
            .accept(n, ClassReader.SKIP_CODE | ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
        String name = obf ? notch.getOrDefault(n.name, n.name) : n.name;
        List<String> parents = new ArrayList<>();
        if (n.superName != null) parents.add(n.superName);
        parents.addAll(n.interfaces);
        if (obf) parents.replaceAll(p -> notch.getOrDefault(p, p));
        Set<String> ms = new HashSet<>(), fs = new HashSet<>();
        if (!obf) {
          for (MethodNode m : n.methods) ms.add(m.name + m.desc);
          for (FieldNode f : n.fields) fs.add(f.name);
        }
        classes.put(name, new Info(parents, ms, fs, mod));
      }
    }
  }

  static List<String> ancestors(String owner) {
    LinkedHashSet<String> visited = new LinkedHashSet<>();
    ArrayDeque<String> work = new ArrayDeque<>();
    work.add(owner);
    while (!work.isEmpty()) {
      String c = work.removeFirst();
      if (!visited.add(c)) continue;
      Info i = classes.get(c);
      if (i != null) work.addAll(i.parents);
    }
    return new ArrayList<>(visited);
  }

  static String resolved(String owner, String name, String desc, boolean field, boolean preserve) {
    if (name.startsWith("func_") || name.startsWith("field_") || name.startsWith("<")) return name;
    List<String> parents = ancestors(owner);
    if (preserve)
      for (String p : parents) {
        Info i = classes.get(p);
        if (i != null
            && i.mod
            && (field ? i.fields.contains(name) : i.methods.contains(name + desc))) return name;
      }
    String target = null;
    for (String p : parents) {
      String next = (field ? fields : methods).get(key(p, name, field ? "" : desc));
      if (next == null) continue;
      if (target != null && !target.equals(next))
        throw new IllegalStateException(
            "ambiguous inherited name " + owner + "." + name + desc + " " + target + " / " + next);
      target = next;
    }
    return target == null ? name : target;
  }

  static boolean requiresModName(String owner, String name, String desc) {
    for (String p : ancestors(owner)) {
      if (p.equals(owner)) continue;
      Info i = classes.get(p);
      if (i != null && i.mod && i.methods.contains(name + desc)) return true;
    }
    return false;
  }

  static int count;

  static void note(String owner, String method, String kind, String from, String to) {
    count++;
    changes.println(owner + "\t" + method + "\t" + kind + "\t" + from + "\t" + to);
  }

  static Object handle(Object input, String owner, String ctx) {
    if (!(input instanceof Handle h)) return input;
    String v =
        resolved(h.getOwner(), h.getName(), h.getDesc(), h.getTag() <= Opcodes.H_PUTSTATIC, true);
    if (v.equals(h.getName())) return input;
    note(owner, ctx, "method/field handle", h.toString(), v);
    return new Handle(h.getTag(), h.getOwner(), v, h.getDesc(), h.isInterface());
  }

  static void bridge(ClassNode n, MethodNode m, String alias, String kind) {
    if (n.methods.stream().anyMatch(a -> a.name.equals(alias) && a.desc.equals(m.desc))) return;
    boolean itf = (n.access & Opcodes.ACC_INTERFACE) != 0;
    int access =
        (m.access & (Opcodes.ACC_PUBLIC | Opcodes.ACC_PROTECTED | Opcodes.ACC_VARARGS))
            | Opcodes.ACC_SYNTHETIC
            | Opcodes.ACC_BRIDGE;
    MethodNode b = new MethodNode(access, alias, m.desc, null, null);
    b.visitCode();
    b.visitVarInsn(Opcodes.ALOAD, 0);
    int local = 1;
    for (Type t : Type.getArgumentTypes(m.desc)) {
      b.visitVarInsn(t.getOpcode(Opcodes.ILOAD), local);
      local += t.getSize();
    }
    b.visitMethodInsn(
        itf ? Opcodes.INVOKEINTERFACE : Opcodes.INVOKEVIRTUAL, n.name, m.name, m.desc, itf);
    b.visitInsn(Type.getReturnType(m.desc).getOpcode(Opcodes.IRETURN));
    b.visitMaxs(Math.max(local, Type.getReturnType(m.desc).getSize()), local);
    b.visitEnd();
    n.methods.add(b);
    note(n.name, m.name + m.desc, kind, alias, m.name);
  }

  static byte[] process(byte[] original) {
    int before = count;
    ClassNode n = new ClassNode();
    ClassReader r = new ClassReader(original);
    r.accept(n, 0);
    List<MethodNode> existing = new ArrayList<>(n.methods);
    for (MethodNode m : existing) {
      String ctx = m.name + m.desc;
      for (AbstractInsnNode ins : m.instructions) {
        if (ins instanceof MethodInsnNode call) {
          String v = resolved(call.owner, call.name, call.desc, false, true);
          if (!v.equals(call.name)) {
            note(n.name, ctx, "method reference", key(call.owner, call.name, call.desc), v);
            call.name = v;
          }
        } else if (ins instanceof FieldInsnNode f) {
          String v = resolved(f.owner, f.name, f.desc, true, true);
          if (!v.equals(f.name)) {
            note(n.name, ctx, "field reference", key(f.owner, f.name, f.desc), v);
            f.name = v;
          }
        } else if (ins instanceof InvokeDynamicInsnNode d) {
          d.bsm = (Handle) handle(d.bsm, n.name, ctx);
          for (int j = 0; j < d.bsmArgs.length; j++)
            d.bsmArgs[j] = handle(d.bsmArgs[j], n.name, ctx);
          if (d.bsm.getOwner().equals("java/lang/invoke/LambdaMetafactory")
              && d.bsmArgs.length > 0
              && d.bsmArgs[0] instanceof Type sam) {
            String impl = Type.getReturnType(d.desc).getInternalName();
            String v = resolved(impl, d.name, sam.getDescriptor(), false, true);
            if (!v.equals(d.name)) {
              note(n.name, ctx, "lambda SAM", key(impl, d.name, sam.getDescriptor()), v);
              d.name = v;
            }
          }
        } else if (ins instanceof LdcInsnNode ldc) ldc.cst = handle(ldc.cst, n.name, ctx);
      }
      if ((m.access & (Opcodes.ACC_STATIC | Opcodes.ACC_PRIVATE)) != 0 || m.name.startsWith("<"))
        continue;
      String vanilla = resolved(n.name, m.name, m.desc, false, false);
      if (!vanilla.equals(m.name)) bridge(n, m, vanilla, "preserve MCP override; add SRG bridge");
      for (String old : reverse.getOrDefault(m.name + m.desc, Set.of())) {
        if (requiresModName(n.name, old, m.desc)
            && resolved(n.name, old, m.desc, false, false).equals(m.name))
          bridge(n, m, old, "restore mod API bridge to existing SRG override");
      }
    }
    if (before == count) return original;
    ClassWriter w = new ClassWriter(r, 0);
    n.accept(w);
    return w.toByteArray();
  }

  public static void main(String[] args) throws Exception {
    mappings(Path.of(args[0]), Path.of(args[1]));
    load(Path.of(args[2]), true, false);
    // Forge 2860's production class file extends notch-named Minecraft classes (e.g. BlockFluidBase
    // -> aow).
    load(Path.of(args[3]), true, false);
    for (int i = 7; i < args.length; i++) load(Path.of(args[i]), true, false);
    load(Path.of(args[4]), false, true);
    try (PrintWriter out = new PrintWriter(args[6], "UTF-8");
        ZipFile z = new ZipFile(args[4]);
        ZipOutputStream dest = new ZipOutputStream(Files.newOutputStream(Path.of(args[5])))) {
      changes = out;
      out.println("class\tmethod\toperation\tfrom\tto");
      for (ZipEntry e : Collections.list(z.entries())) {
        byte[] data = z.getInputStream(e).readAllBytes();
        if (e.getName().endsWith(".class")) data = process(data);
        ZipEntry copy = new ZipEntry(e.getName());
        copy.setTime(e.getTime());
        dest.putNextEntry(copy);
        dest.write(data);
        dest.closeEntry();
      }
    }
    System.out.println("Applied " + count + " mapper operations.");
  }
}
