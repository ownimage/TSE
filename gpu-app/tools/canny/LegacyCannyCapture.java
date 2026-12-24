package com.ownimage.perception.transform.cannyEdge;

// Test-only instrumentation. Compiled against the unchanged Java application.
import com.ownimage.framework.control.control.IControl;
import com.ownimage.framework.control.type.IPictureSource;
import com.ownimage.framework.math.Point;
import com.ownimage.framework.persist.PersistDB;
import com.ownimage.framework.util.KColor;
import com.ownimage.framework.util.immutable.ImmutableMap2D;
import com.ownimage.perception.app.Services;
import com.ownimage.perception.pixelMap.IPixelMapTransformSource;
import com.ownimage.perception.pixelMap.IPixelChain.Thickness;
import com.ownimage.perception.pixelMap.immutable.*;
import com.ownimage.perception.pixelMap.services.*;
import com.ownimage.perception.render.TransformResult;
import com.ownimage.perception.render.TransformResultBatch;
import com.ownimage.perception.transform.CannyEdgeTransform;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import javax.imageio.ImageIO;
import java.awt.Color;
import java.awt.image.BufferedImage;
import java.io.*;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.function.BiPredicate;
import java.util.logging.LogManager;
import java.util.zip.GZIPOutputStream;

public final class LegacyCannyCapture {
    static Path root, out;
    static AnnotationConfigApplicationContext context;
    static PixelMapService maps;
    static PixelMapApproximationService approximation;
    static PixelMapTransformService rendering;
    static PixelMapActionService actions;
    static PixelService pixels;
    static final List<Object> cases = new ArrayList<>();

    public static void main(String[] args) throws Exception {
        LogManager.getLogManager().reset();
        com.ownimage.framework.undo.UndoRedoBuffer undo = new com.ownimage.framework.undo.UndoRedoBuffer(100);
        com.ownimage.framework.view.factory.ViewFactory.setViewFactory(
            (com.ownimage.framework.view.factory.IViewFactory)Proxy.newProxyInstance(
                LegacyCannyCapture.class.getClassLoader(), new Class<?>[]{com.ownimage.framework.view.factory.IViewFactory.class},
                (o,m,a) -> { if(m.getName().equals("getPropertiesUndoRedoBuffer"))return undo;
                    if(m.getName().equals("getViewFactoryPropertiesViewable"))return com.ownimage.framework.control.container.NullContainer.NullContainer;
                    throw new UnsupportedOperationException("Headless fixture unexpectedly requested view: "+m.getName()); }));
        root = Paths.get(args[0]); out = Paths.get(args[1]); Files.createDirectories(out);
        context = new AnnotationConfigApplicationContext(Config.class);
        maps = context.getBean(PixelMapService.class);
        approximation = context.getBean(PixelMapApproximationService.class);
        rendering = context.getBean(PixelMapTransformService.class);
        actions = context.getBean(PixelMapActionService.class);
        pixels = context.getBean(PixelService.class);
        captureControls();
        detector("detector-default", false);
        detector("detector-normalized", true);
        hysteresis();
        probes();
        topology("straight", (x,y) -> y == 10 && x >= 4 && x <= 27);
        topology("junction", (x,y) -> (y == 15 && x >= 4 && x <= 27) || (x == 15 && y >= 5 && y <= 25));
        topology("loop", (x,y) -> ((y == 6 || y == 24) && x >= 6 && x <= 25) || ((x == 6 || x == 25) && y >= 6 && y <= 24));
        topology("diagonal", (x,y) -> x == y && x >= 4 && x <= 26);
        topology("border", (x,y) -> (x == 0 || x == 31) && y >= 4 && y <= 26);
        topology("bristle", (x,y) -> y == 15 && x >= 4 && x <= 27 || x == 15 && y == 16);
        topology("arc", (x,y) -> x >= 3 && x <= 28 && y == (int)Math.round(5 + .085 * (x-15)*(x-15)));
        topology("empty", (x,y) -> false);
        saved("saved-ny2", "NY2.transform");
        saved("saved-ny2-test", "perception/src/test/resources/com/ownimage/perception/pixelMap/services/NY2.transform");
        saved("saved-newcastle", "Newcastle.transform");
        write("index.json", obj("schema",1,"java",System.getProperty("java.version"),
            "coordinate_contract","Java Y-up; arrays row-major x+y*width; PNGs top-left",
            "cases",cases));
        context.close();
        System.out.println("Captured " + cases.size() + " cases in " + out);
        System.exit(0); // legacy Services owns long-lived queues
    }

    static Map<String,Object> obj(Object... pairs) {
        Map<String,Object> m = new LinkedHashMap<>();
        for(int i=0;i<pairs.length;i+=2) m.put((String)pairs[i],pairs[i+1]);
        return m;
    }
    static Object field(Object o, String name) throws Exception {
        Field f=o.getClass().getDeclaredField(name); f.setAccessible(true); return f.get(o);
    }
    static void set(Object o,String name,Object value) throws Exception {
        Field f=o.getClass().getDeclaredField(name); f.setAccessible(true); f.set(o,value);
    }
    static Object call(Object o,String name,Class<?>[] types,Object... args) throws Exception {
        Method m=o.getClass().getDeclaredMethod(name,types); m.setAccessible(true);
        try { return m.invoke(o,args); } catch(InvocationTargetException e) {throw new RuntimeException(name,e.getCause());}
    }
    static void call(Object o,String name) throws Exception {call(o,name,new Class<?>[0]);}
    static void write(String name,Object data) throws Exception {
        Path path=out.resolve(name); Files.createDirectories(path.getParent());
        OutputStream stream=Files.newOutputStream(path);
        if(name.endsWith(".gz")) stream=new GZIPOutputStream(stream);
        try(Writer w=new BufferedWriter(new OutputStreamWriter(stream,StandardCharsets.UTF_8))) { json(w,data); w.write('\n'); }
    }
    static void json(Writer w,Object value) throws IOException {
        if(value==null) {w.write("null"); return;}
        if(value instanceof Number) {
            if(!Double.isFinite(((Number)value).doubleValue())) {json(w,value.toString());return;}
            w.write(value.toString()); return;
        }
        if(value instanceof Boolean) {w.write(value.toString());return;}
        if(value instanceof Map) {
            w.write('{'); boolean first=true;
            for(Object entry:((Map<?,?>)value).entrySet()) {
                Map.Entry<?,?> e=(Map.Entry<?,?>)entry; if(!first) w.write(',');first=false;
                json(w,e.getKey().toString()); w.write(':'); json(w,e.getValue());
            } w.write('}');return;
        }
        if(value instanceof Iterable || value.getClass().isArray()) {
            w.write('['); boolean first=true;
            int n=value.getClass().isArray()?Array.getLength(value):0;
            Iterable<?> values=value instanceof Iterable?(Iterable<?>)value:() -> new Iterator<Object>() {
                int i=0; public boolean hasNext(){return i<n;} public Object next(){return Array.get(value,i++);}
            };
            for(Object item:values) {if(!first)w.write(',');first=false;json(w,item);} w.write(']');return;
        }
        String s=value.toString();w.write('"');
        for(int i=0;i<s.length();i++) {char c=s.charAt(i);if(c=='"'||c=='\\'){w.write('\\');w.write(c);}else if(c<32)w.write(String.format("\\u%04x",(int)c));else w.write(c);}
        w.write('"');
    }
    static Object color(Color c) {return new int[]{c.getRed(),c.getGreen(),c.getBlue(),c.getAlpha()};}
    static double[] point(Point p) {return new double[]{p.getX(),p.getY()};}
    static void register(String name,String kind) {cases.add(obj("name",name,"kind",kind,"data",name+".json.gz"));System.out.println(name);}

    static void captureControls() throws Exception {
        CannyEdgeTransform t=new CannyEdgeTransform(Services.getServices().getPerception());
        GenerateEdgesDialog g=new GenerateEdgesDialog(t,"Capture","edge");
        List<Object> result=new ArrayList<>();
        for(Object owner:new Object[]{t,g}) for(Field f:owner.getClass().getDeclaredFields()) {
            if(!IControl.class.isAssignableFrom(f.getType())) continue; f.setAccessible(true);
            IControl<?,?,?,?> c=(IControl<?,?,?,?>)f.get(owner);
            if(c==null)continue;
            Map<String,Object> r=obj("owner",owner.getClass().getSimpleName(),"field",f.getName(),"label",c.getDisplayName(),"property",c.getPropertyName(),"enabled",c.isEnabled());
            Object value=c.getValue();
            r.put("default",value instanceof Color?color((Color)value):value instanceof IPictureSource?
                obj("width",((IPictureSource)value).getWidth(),"height",((IPictureSource)value).getHeight()):value==null?null:value.toString());
            if(c.getMetaType()!=null)for(String name:new String[]{"getMin","getMax","getStep"}) try {r.put(name.substring(3).toLowerCase(Locale.ROOT),c.getMetaType().getClass().getMethod(name).invoke(c.getMetaType()));}catch(NoSuchMethodException ignored){}
            result.add(r);
        }
        write("controls.json",result);
    }
    static CannyEdgeDetector detectorInstance(int w,int h) throws Exception {
        CannyEdgeTransform t=new CannyEdgeTransform(Services.getServices().getPerception());
        CannyEdgeDetector d=new CannyEdgeDetector(t);
        set(d,"width",w);set(d,"height",h);set(d,"picsize",w*h);call(d,"initArrays");
        return d;
    }
    static void detector(String name,boolean normalized) throws Exception {
        int w=160,h=128; CannyEdgeDetector d=detectorInstance(w,h);
        IPictureSource source=new IPictureSource() {
            public int getWidth(){return w;} public int getHeight(){return h;}
            public Optional<Color> getColor(int x,int y) {
                int v=x<43?24:x<105?205:93;
                if(x>20&&x<120&&y>27&&y<76)v=250;
                if(Math.abs(y-(x*.57+8))<2)v=3;
                return Optional.of(new Color(v,(v+x/4)%256,(v+y/3)%256,(x<15?0:255)));
            }
        };
        d.setSourceImage(source);d.setGaussianKernelRadius(5.61f);d.setGaussianKernelWidth(13);
        d.setLowThreshold(.01f);d.setHighThreshold(.01f);d.setContrastNormalized(normalized);
        BufferedImage input=new BufferedImage(w,h,BufferedImage.TYPE_INT_ARGB);
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)input.setRGB(x,h-1-y,source.getColor(x,y).orElseThrow().getRGB());
        ImageIO.write(input,"PNG",out.resolve(name+"-input.png").toFile());
        Map<String,Object> r=obj("implementation","CannyEdgeDetector (SINGLE_THREAD; UI parameter defaults)","width",w,"height",h,"radius",5.61,"kernel_width",13,"low_ui",1,"high_ui",1,"low_integer",1,"high_integer",1,"contrast_normalized",normalized);
        call(d,"readLuminance");r.put("luminance",((int[])field(d,"data")).clone());
        if(normalized)call(d,"normalizeContrast");r.put("normalized_luminance",((int[])field(d,"data")).clone());
        call(d,"computeGradients",new Class<?>[]{float.class,int.class},5.61f,13);
        for(String s:new String[]{"xConv","yConv","xGradient","yGradient","magnitude"})r.put(s,field(d,s));
        call(d,"performHysteresis",new Class<?>[]{int.class,int.class},1,1);
        r.put("hysteresis",((int[])field(d,"data")).clone());
        call(d,"thresholdEdges");
        int[] raw=(int[])field(d,"data");
        ImmutablePixelMap map=map(w,h,(x,y)->raw[x+y*w]==-1,true);
        r.put("raw_map",snapshot(map));
        call(d,"writeEdges",new Class<?>[]{int[].class},(Object)raw);
        r.put("detector_map",snapshot(d.getEdgeData()));
        r.put("stages",stages(d.getEdgeData()));
        write(name+".json.gz",r);mask(name+"-raw.png",map);register(name,"detector");
    }
    static ImmutablePixelMap map(int w,int h,BiPredicate<Integer,Integer> pred,boolean wrap) {
        ImmutableMap2D<Byte> data=new ImmutableMap2D<>(w,h,(byte)0);
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)if(pred.test(x,y))data=data.set(x,y,com.ownimage.perception.pixelMap.PixelConstants.EDGE);
        return ImmutablePixelMap.builder().width(w).height(h).is360(wrap).data(data).build();
    }
    static Map<String,Object> snapshot(ImmutablePixelMap m) {
        List<Object> edge=new ArrayList<>(),nodes=new ArrayList<>(),chains=new ArrayList<>();
        for(int y=0;y<m.height();y++)for(int x=0;x<m.width();x++) {
            if(pixels.isEdge(m,x,y))edge.add(new int[]{x,y});
            if(pixels.isNode(m,x,y))nodes.add(new int[]{x,y});
        }
        List<ImmutablePixelChain> sorted=new ArrayList<>();m.pixelChains().forEach(sorted::add);
        sorted.sort(Comparator.comparing((ImmutablePixelChain pc) -> pc.pixels().stream().map(p->p.getX()+":"+p.getY()).collect(java.util.stream.Collectors.joining(";")))
            .thenComparing(pc -> pc.color().map(c -> Integer.toString(c.getRGB())).orElse("")));
        int segmentCount=0;
        for(PixelChain pc:sorted) {
            List<Object> ps=new ArrayList<>(),vs=new ArrayList<>(),ss=new ArrayList<>();
            pc.pixels().forEach(p->ps.add(new int[]{p.getX(),p.getY()}));
            pc.vertexes().forEach(v->vs.add(obj("index",v.getVertexIndex(),"pixel_index",v.getPixelIndex(),"position",point(v.getPosition()))));
            pc.segments().forEach(s->{Map<String,Object> row=obj("index",s.getSegmentIndex(),"start_position",s.getStartPosition(),"p0",point(s.getStartUHVWPoint(pc)),"p2",point(s.getEndUHVWPoint(pc)),"length",s.getLength(m,pc));
                row.put("kind",s instanceof CurveSegment?"quadratic":"straight");
                if(s instanceof CurveSegment) {CurveSegment q=(CurveSegment)s;row.put("p1",point(q.getP1()));row.put("a",point(q.getA()));row.put("b",point(q.getB()));} ss.add(row);});
            segmentCount+=ss.size();
            chains.add(obj("pixels",ps,"vertices",vs,"segments",ss,"length",pc.length(),"thickness",pc.thickness(),"color",pc.color().map(LegacyCannyCapture::color).orElse(null),"loop",ps.size()>1&&Arrays.equals((int[])ps.get(0),(int[])ps.get(ps.size()-1))));
        }
        Map<PixelChain,Integer> ids=new HashMap<>();for(int i=0;i<sorted.size();i++)ids.put(sorted.get(i),i);
        List<Node> actualNodes=new ArrayList<>(m.nodes().toHashMap().values());
        actualNodes.sort(Comparator.comparingInt(Node::getY).thenComparingInt(Node::getX));
        List<Object> links=new ArrayList<>();int dangling=0;
        for(Node node:actualNodes) {
            List<Integer> refs=new ArrayList<>();
            for(PixelChain chain:node.pixelChains().stream().collect(java.util.stream.Collectors.toList())) {int id=ids.getOrDefault(chain,-1);refs.add(id);if(id<0)dangling++;}
            Collections.sort(refs);links.add(obj("pixel",new int[]{node.getX(),node.getY()},"chains",refs));
        }
        return obj("width",m.width(),"height",m.height(),"is360",m.is360(),"edges",edge,"nodes",nodes,"node_links",links,"dangling_node_chain_references",dangling,"chains",chains,"segment_count",segmentCount);
    }
    static List<Object> stages(ImmutablePixelMap initial) throws Exception {
        List<Object> result=new ArrayList<>(); ImmutablePixelMap m=initial.withAutoTrackChanges(false);
        double tol=1.2/m.height();
        String[] names={"process01_reset","process02_thin","process03_generateNodes","process03b_removeEdgesBetweenTwoNodes","process04b_removeBristles","process04a_removeLoneNodes","process05_generateChains","process05a_findLoops","process06_straightLinesRefineCorners","process07_mergeChains","process08_refine","process09_connectNodes"};
        for(String name:names) {
            Method method=Arrays.stream(approximation.getClass().getMethods()).filter(x->x.getName().equals(name)).findFirst().orElseThrow();
            Object[] args=new Object[method.getParameterCount()]; args[0]=m; int doubles=0;
            for(int i=1;i<args.length;i++)if(method.getParameterTypes()[i]==double.class)args[i]=doubles++==0?tol:1.2;
            try {m=(ImmutablePixelMap)method.invoke(approximation,args);result.add(obj("stage",name,"map",snapshot(m)));}
            catch(InvocationTargetException e){throw new RuntimeException(name,e.getCause());}
        }
        return result;
    }
    static void topology(String name,BiPredicate<Integer,Integer> pred) throws Exception {
        ImmutablePixelMap initial=map(32,32,pred,false);
        List<Object> history=stages(initial);
        ImmutablePixelMap finalMap=approximation.actionProcess(initial,1.2/32,1.2,null);
        Map<String,Object> r=obj("input",snapshot(initial),"stages",history,"final",snapshot(finalMap));
        Map<String,Object> style=style(32);
        if(name.equals("straight")) {
            List<Object> edits=new ArrayList<>();
            ImmutablePixelMap on=finalMap.withAutoTrackChanges(true);
            for(int x:new int[]{12,18}) {on=actions.actionVertexAdd(on,Pixel.of(x,10,32),1.2);edits.add(obj("action","vertex-add","pixel",new int[]{x,10},"map",snapshot(on)));}
            on=actions.actionVertexRemove(on,Pixel.of(12,10,32),1.2);edits.add(obj("action","vertex-remove","pixel",new int[]{12,10},"map",snapshot(on)));
            on=actions.actionSetPixelChainChangeColor(on,Collections.singletonList(XY.of(15,10)),Color.RED);edits.add(obj("action","chain-color","map",snapshot(on)));
            on=actions.actionSetPixelChainThickness(on,Collections.singletonList(XY.of(15,10)),pc->Thickness.Thick);edits.add(obj("action","chain-thickness","map",snapshot(on)));
            on=actions.actionPixelOff(on,XY.of(15,10),1,1.2/32,1.2);edits.add(obj("action","pixel-off","map",snapshot(on)));
            on=actions.actionPixelOn(on,XY.of(15,10),1.2/32,1.2);edits.add(obj("action","pixel-on","map",snapshot(on)));
            on=actions.actionPixelToggle(on,XY.of(15,10),1.2/32,1.2);edits.add(obj("action","pixel-toggle","map",snapshot(on)));
            on=actions.actionDeletePixelChain(on,Collections.singletonList(XY.of(8,10)),1.2/32,1.2);edits.add(obj("action","delete-chain","map",snapshot(on)));
            on=actions.actionPixelChainDeleteAllButThis(on,Pixel.of(22,10,32));edits.add(obj("action","keep-chain","map",snapshot(on)));
            r.put("edits",edits);
        }
        write(name+".json.gz",r);mask(name+"-input.png",initial);mask(name+"-cleaned.png",finalMap);
        render(name+"-styled.png",finalMap,style,192,192,2);
        register(name,"topology");
    }
    static Map<String,Object> style(int h) {
        return obj("getHeight",h,"getLineColor",Color.BLACK,"getLineCurvePreference",1.2,"getLineEndLengthPercent",10,
            "getLineEndLengthPixel",50,"getLineEndLengthType",CannyEdgeTransform.LineEndLengthType.Pixels,"getLineEndShape",CannyEdgeTransform.LineEndShape.Curved,
            "getLineEndThickness",.5,"getLineOpacity",1.,"getLineTolerance",1.2,"getLongLineThickness",1.5,"getMediumLineThickness",1.,"getShortLineThickness",.5,
            "getPixelColor",Color.BLACK,"getShadowColor",Color.WHITE,"getShadowOpacity",1.,"getShadowThickness",1.,"getShadowXOffset",1.,"getShadowYOffset",1.,
            "getShowPixels",false,"getShowLines",true,"getShowShadow",false,"whiteFade",0.);
    }
    static IPixelMapTransformSource source(Map<String,Object> style) {
        return (IPixelMapTransformSource)Proxy.newProxyInstance(LegacyCannyCapture.class.getClassLoader(),new Class<?>[]{IPixelMapTransformSource.class},(o,m,args)->{
            if(!style.containsKey(m.getName()))throw new IllegalArgumentException(m.getName());return style.get(m.getName());});
    }
    static void render(String file,ImmutablePixelMap map,Map<String,Object> style,int w,int h,int n) throws Exception {
        BufferedImage image=new BufferedImage(w,h,BufferedImage.TYPE_INT_ARGB);
        IPixelMapTransformSource s=source(style); TransformResultBatch batch=new TransformResultBatch(Services.getServices().getRenderService(),1);
        set(batch,"mBatchSize",1);
        for(int y=0;y<h;y++)for(int x=0;x<w;x++) {
            double[] sum=new double[4];
            for(int sy=0;sy<n;sy++)for(int sx=0;sx<n;sx++) {
                double u=(x+(sx+.5)/n)/w,v=1-(y+(sy+.5)/n)/h;
                TransformResult result=new TransformResult(batch,0,0,0,u,v,0,0,0,0);
                rendering.transform(map,s,result);
                double fade=(double)style.get("whiteFade");if(fade!=0)result.setColor(KColor.fade(result.getColor(),Color.WHITE,fade));
                result.setColor(Color.WHITE);
                sum[0]+=result.getR();sum[1]+=result.getG();sum[2]+=result.getB();sum[3]+=result.getA();
            }
            image.setRGB(x,y,new Color((float)(sum[0]/(n*n)),(float)(sum[1]/(n*n)),(float)(sum[2]/(n*n)),(float)(sum[3]/(n*n))).getRGB());
        }
        ImageIO.write(image,"PNG",out.resolve(file).toFile());
    }
    static void mask(String file,ImmutablePixelMap map) throws Exception {
        BufferedImage image=new BufferedImage(map.width(),map.height(),BufferedImage.TYPE_BYTE_GRAY);
        for(int y=0;y<map.height();y++)for(int x=0;x<map.width();x++)image.setRGB(x,map.height()-1-y,pixels.isEdge(map,x,y)?0xffffffff:0xff000000);
        ImageIO.write(image,"PNG",out.resolve(file).toFile());
    }
    static void hysteresis() throws Exception {
        CannyEdgeDetector d=detectorInstance(9,9);int[] magnitude=(int[])field(d,"magnitude");
        // A single strong center and four weak arms. All eight-connected candidates belong.
        for(int i=1;i<=7;i++){magnitude[4+9*i]=5;magnitude[i+9*4]=5;}magnitude[4+9*4]=20;
        call(d,"performHysteresis",new Class<?>[]{int.class,int.class},5,10);
        write("hysteresis-branch.json.gz",obj("width",9,"height",9,"low",5,"high",10,"magnitude",magnitude,"legacy",field(d,"data")));
        register("hysteresis-branch","discrepancy");
    }
    static void probes() throws Exception {
        ImmutablePixelMap border=map(32,32,(x,y)->x==31&&y==10,true);
        Map<String,Object> r=obj("lookup_negative_x",maps.getOptionalPixelAt(border,-1,10).map(p->new int[]{p.getX(),p.getY()}).orElse(null),
            "neighbor_negative_x_is_edge",pixels.isEdge(border,-1,10),"negative_y_present",maps.getOptionalPixelAt(border,0,-1).isPresent());
        TransformResultBatch batch=new TransformResultBatch(Services.getServices().getRenderService(),1);set(batch,"mBatchSize",1);
        TransformResult partial=new TransformResult(batch,0,0,0,.5,.5,.2f,.1f,0,.5f);
        Map<String,Object> s=style(32);s.put("getShowLines",false);
        rendering.transform(map(32,32,(x,y)->false,false),source(s),partial);
        r.put("partial_alpha_empty_canny",new float[]{partial.getR(),partial.getG(),partial.getB(),partial.getA()});
        partial.setColor(KColor.fade(partial.getColor(),Color.WHITE,.5));
        r.put("then_white_fade_half",new float[]{partial.getR(),partial.getG(),partial.getB(),partial.getA()});
        write("semantic-probes.json.gz",r);register("semantic-probes","discrepancy");

        // Known analytic quadratic, independent of the fitting implementation.
        Point p0=new Point(.2,.2),p1=new Point(.5,.85),p2=new Point(.8,.2);
        var ps=new com.ownimage.framework.util.immutable.ImmutableVectorClone<Pixel>();
        for(int i=0;i<=24;i++){double t=i/24.;double x=(1-t)*(1-t)*.2+2*t*(1-t)*.5+t*t*.8;double y=(1-t)*(1-t)*.2+2*t*(1-t)*.85+t*t*.2;ps=ps.add(Pixel.of((int)(x*128),(int)(y*128),128));}
        var vs=new com.ownimage.framework.util.immutable.ImmutableVectorClone<Vertex>().add(ImmutableVertex.of(0,0,p0)).add(ImmutableVertex.of(1,24,p2));
        var q=ImmutableCurveSegment.builder().segmentIndex(0).startPosition(0).a(p0.add(p2).minus(p1.multiply(2))).b(p1.minus(p0).multiply(2)).p1(p1).build();
        var ss=new com.ownimage.framework.util.immutable.ImmutableVectorClone<Segment>().add(q);
        ImmutablePixelChain chain=ImmutablePixelChain.of(ps,vs,ss,2*Math.hypot(.3,.65),Thickness.Thick);
        ImmutablePixelMap m=maps.addPixelChain(map(128,128,(x,y)->false,false),chain);
        Map<String,Object> curveStyle=style(128);curveStyle.put("getLongLineThickness",3.);
        List<Object> styles=new ArrayList<>();
        for(CannyEdgeTransform.LineEndShape shape:CannyEdgeTransform.LineEndShape.values()) {
            curveStyle.put("getLineEndShape",shape);render("quadratic-"+shape+".png",m,curveStyle,256,256,2);
            styles.add(shape.toString());
        }
        curveStyle.put("getShowShadow",true);curveStyle.put("getShadowColor",new Color(40,110,240));curveStyle.put("getShadowXOffset",15.);curveStyle.put("getShadowYOffset",10.);curveStyle.put("getShadowThickness",2.);
        render("quadratic-shadow.png",m,curveStyle,256,256,2);
        ImmutablePixelMap overlap=maps.addPixelChain(map(128,128,(x,y)->false,false),chain.withColor(Color.RED));
        overlap=maps.addPixelChain(overlap,chain.withColor(Color.BLUE));
        Color selected=rendering.transformGetLineColor(overlap,source(style(128)),new Point(.5,.525),new Color(0,0,0,0),false);
        write("quadratic.json.gz",obj("map",snapshot(m),"styles",styles,"overlap_map",snapshot(overlap),"overlap_candidates",Arrays.asList(color(Color.RED),color(Color.BLUE)),"overlap_selected",color(selected),"samples_per_axis",2));
        register("quadratic","geometry");
    }
    static void saved(String name,String path) throws Exception {
        PersistDB db;try(InputStream is=Files.newInputStream(root.resolve(path))){db=new PersistDB(is);}
        String prefix=db.stringPropertyNames().stream().filter(k->k.endsWith(".name")&&db.getProperty(k).equals("cannyEdge")).sorted().findFirst().orElseThrow();
        prefix=prefix.substring(0,prefix.length()-5)+".cannyEdge";
        ImmutablePixelMap m=maps.read(db,prefix);
        if(m.pixelChains().size()==0)throw new IllegalStateException("No saved chains: "+path);
        Map<String,Object> s=style(m.height());
        for(String getter:new ArrayList<>(s.keySet())) {
            String prop=getter.startsWith("get")?Character.toLowerCase(getter.charAt(3))+getter.substring(4):getter;
            if(getter.equals("getLineEndLengthPixel"))prop="lineEndLengthPixels";
            if(getter.equals("getLineEndThickness"))prop="LineEndThickness";
            if(getter.equals("getLineCurvePreference"))prop="curvePreference";
            String raw=db.getProperty(prefix+"."+prop);if(raw==null)continue;
            Object old=s.get(getter);Object value=old instanceof Color?new Color(Integer.parseInt(raw),true):old instanceof Boolean?Boolean.valueOf(raw):old instanceof Integer?Integer.valueOf(raw):old instanceof Double?Double.valueOf(raw):old instanceof CannyEdgeTransform.LineEndShape?CannyEdgeTransform.LineEndShape.valueOf(raw):CannyEdgeTransform.LineEndLengthType.valueOf(raw);
            s.put(getter,value);
        }
        Map<String,Object> settings=new TreeMap<>();for(String k:db.stringPropertyNames())if(k.startsWith(prefix)&&!k.endsWith(".data")&&!k.endsWith(".objects"))settings.put(k,db.getProperty(k));
        write(name+".json.gz",obj("source",path,"prefix",prefix,"settings",settings,"map",snapshot(m)));
        mask(name+"-edges.png",m);render(name+"-styled.png",m,s,160,160,2);register(name,"saved");
    }
}
