package com.riseon.cockdex;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

public final class ConnectionRoutesCheck {
    private static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    public static void main(String[] args) {
        String oldLan="http://192.168.0.25:8765", newLan="http://192.168.43.100:8765";
        String tail="http://pc.tailabcd.ts.net:8765", ip="http://100.73.36.27:8765";
        List<String> saved=Arrays.asList(oldLan,tail,ip);
        List<String> learned=ConnectionRoutes.merge(newLan,Collections.singletonList(newLan),saved,true);
        check(learned.contains(tail) && learned.contains(ip),"Hotspot change must retain paired stable routes");
        List<String> cell=ConnectionRoutes.ordered(newLan,learned,false,true);
        check(cell.get(0).equals(newLan) && ConnectionRoutes.tailnet(cell.get(1)),"A healthy current origin stays stable; cellular fallback prefers tailnet");
        check(ConnectionRoutes.ordered(ip,Arrays.asList(ip,tail),false,false).get(0).equals(tail),"Serve DNS route replaces a failed raw tailnet IP whose Host returns 404");
        check(ConnectionRoutes.ordered(oldLan,saved,true,true).get(0).equals(oldLan),"Wi-Fi may prefer live LAN");
        check(!ConnectionRoutes.ordered(oldLan,saved,true,false).get(0).equals(oldLan),"Failed current address must not block alternates");
        check(ConnectionRoutes.ordered(oldLan,Collections.emptyList(),false,true).contains(oldLan),"Current address remains a fallback with no saved aliases");
        check(!ConnectionRoutes.merge(newLan,Collections.singletonList(newLan),saved,false).contains(tail),"Different pairing must never inherit old PC routes");
        List<String> bounded=ConnectionRoutes.merge(newLan,Arrays.asList("http://127.0.0.1:8765","http://localhost:8765","http://bad/path","http://user:password@pc:8765","bad",tail),saved,true);
        check(bounded.size()<=8 && bounded.contains(tail) && !bounded.contains("http://127.0.0.1:8765"),"Invalid/loopback origins excluded");
        check(ConnectionRoutes.tailnet("http://100.64.0.1:8765") && ConnectionRoutes.tailnet("http://100.127.255.254:8765") && !ConnectionRoutes.tailnet("http://100.128.0.1:8765"),"CGNAT boundary classification");
        check(ConnectionRoutes.probeMillis(tail)>=8000 && ConnectionRoutes.connectMillis(tail)>=4000,"Relayed tailnet gets bounded handshake time");
        check(ConnectionRoutes.retryMillis(0)==2000 && ConnectionRoutes.retryMillis(10)==30000,"Foreground retries back off and cap");
        check(ConnectionRoutes.keepCurrentPage(true,oldLan,oldLan,"paired-cookie","paired-cookie"),"Healthy same-origin resume must preserve the current page");
        check(!ConnectionRoutes.keepCurrentPage(true,oldLan,oldLan,"","paired-cookie"),"Missing current-origin cookie must restore proven alias credentials before reload");
        check(!ConnectionRoutes.keepCurrentPage(true,oldLan,oldLan,"stale-cookie","paired-cookie"),"A different current-origin cookie must not skip restoring the validated pairing");
        check(!ConnectionRoutes.keepCurrentPage(true,oldLan,tail,"paired-cookie","paired-cookie"),"Changing authenticated origins must navigate to the recovered route");
        check(!ConnectionRoutes.keepCurrentPage(false,oldLan,oldLan,"paired-cookie","paired-cookie"),"Explicit failed-load recovery must reload even with the same cookie");
        check(!ConnectionRoutes.keepCurrentPage(true,oldLan,oldLan,"",""),"Missing credentials cannot be treated as a healthy paired page");
        ConnectionRoutes.Candidates candidates=new ConnectionRoutes.Candidates();
        String paired="12345678-1234-1234-1234-123456789abc",other="87654321-4321-4321-4321-cba987654321";
        check(!candidates.add(newLan,other,paired),"A similarly named PC with another ID must not enter the discovery queue");
        check(!candidates.add("http://127.0.0.1:8765",paired,paired),"Discovery cannot introduce loopback endpoints");
        check(candidates.add(newLan+"/",paired,paired),"Same-PC newly discovered origins survive a busy worker");
        check(!candidates.add(newLan,paired,paired),"Repeated announcement deduplicates the same normalized origin");
        check(newLan.equals(candidates.poll()) && candidates.poll()==null,"Queued address drains once for proof after the worker finishes");
        for(int n=1;n<=12;n++) candidates.add("http://192.168.43."+n+":8765",paired,paired);
        int count=0;while(candidates.poll()!=null)count++;
        check(count==8,"Untrusted announcement backlog is bounded");
        candidates.add(newLan,paired,paired);candidates.clear();
        check(candidates.poll()==null,"Selection/lifecycle reset discards obsolete candidates");
        System.out.println("PASS network switch: stable healthy origin, authenticated tailnet fallback, bounded same-ID discovery queue, identity isolation, cookie restoration, deadlines and retry cap");
    }
}
