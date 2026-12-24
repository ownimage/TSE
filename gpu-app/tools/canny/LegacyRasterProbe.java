package com.ownimage.perception.transform.cannyEdge;

// Test-only solid-image border probe, compiled against unchanged Java classes.
import java.lang.reflect.*;
import java.util.Arrays;

public final class LegacyRasterProbe {
    static void set(Object target,String name,Object value) throws Exception {
        Field f=target.getClass().getDeclaredField(name);f.setAccessible(true);f.set(target,value);
    }
    static Object get(Object target,String name) throws Exception {
        Field f=target.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(target);
    }
    public static void main(String[] args) throws Exception {
        java.util.logging.LogManager.getLogManager().reset();
        System.out.print("{\"size\":[83,71],\"radius\":5.61,\"kernel_width\":13,\"cases\":[");
        for(int value:new int[]{0,173,255}) {
            CannyEdgeDetector d=new CannyEdgeDetector(null);
            set(d,"width",83);set(d,"height",71);set(d,"picsize",83*71);
            Method init=d.getClass().getDeclaredMethod("initArrays");init.setAccessible(true);init.invoke(d);
            Arrays.fill((int[])get(d,"data"),value);
            Method gradients=d.getClass().getDeclaredMethod("computeGradients",float.class,int.class);
            gradients.setAccessible(true);gradients.invoke(d,5.61f,13);
            if(value!=0)System.out.print(",");
            System.out.print("{\"luminance\":"+value+",\"suppressed_nonzero\":[");
            int[] m=(int[])get(d,"magnitude");boolean first=true;
            for(int i=0;i<m.length;i++)if(m[i]!=0) {
                if(!first)System.out.print(",");first=false;
                System.out.print("["+(i%83)+","+(i/83)+","+m[i]+"]");
            }
            System.out.print("]}");
        }
        System.out.println("]}");
        System.exit(0); // legacy static context owns queues
    }
}
