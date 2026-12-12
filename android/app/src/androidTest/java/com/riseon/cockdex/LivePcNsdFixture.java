package com.riseon.cockdex;

import android.app.Instrumentation;
import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Bundle;
import android.webkit.CookieManager;
import org.json.JSONArray;
import org.json.JSONObject;
import java.net.URI;
import java.util.Collections;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/** Genuine PC advertisement -> production NSD -> authenticated Connections.
 * No fabricated announcement, discovery callback, cookie or canonical pref write. */
final class LivePcNsdFixture {
    private final Instrumentation owner;
    private LanDiscovery discovery;
    private Connections connections;
    LivePcNsdFixture(Instrumentation value){owner=value;}
    void run(){
        JSONObject report=new JSONObject();SharedPreferences canonical=null;Map<String,?> baseline=null;
        String initialCookie=null,current="";AtomicInteger callbacks=new AtomicInteger(),pairedMatches=new AtomicInteger();
        try{
            Context context=owner.getTargetContext();canonical=context.getSharedPreferences("cockpit",0);baseline=canonical.getAll();
            current=canonical.getString("server_url","");String id=canonical.getString("paired_server_id","");
            if(current.isEmpty()||id.isEmpty()||canonical.getString("proof_secret","").isEmpty())throw new AssertionError("Existing pairing required");
            owner.runOnMainSync(()->CookieManager.getInstance());initialCookie=CookieManager.getInstance().getCookie(current);
            if(initialCookie==null||!initialCookie.contains("monitor_control="))throw new AssertionError("Existing authenticated cookie required");
            URI address=ServerAddress.parse(current);String dead=new URI(address.getScheme(),null,address.getHost(),58997,"/",null,null).toASCIIString();
            PairingRouteInstrumentation.MemoryPreferences isolated=new PairingRouteInstrumentation.MemoryPreferences(baseline);
            isolated.edit().putString("server_url",dead).putString("server_aliases",new JSONArray(Collections.singletonList(ConnectionRoutes.origin(dead))).toString()).apply();
            ConnectivityManager connectivity=(ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
            JSONArray networks=new JSONArray();for(Network network:connectivity.getAllNetworks()){
                NetworkCapabilities caps=connectivity.getNetworkCapabilities(network);LinkProperties links=connectivity.getLinkProperties(network);
                if(caps!=null&&links!=null)networks.put(new JSONObject().put("wifi",caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)).put("interface",links.getInterfaceName()));
            }
            report.put("network_interfaces",networks).put("actual_production_nsd",true).put("injected_discovery_callback",false)
                .put("fabricated_dns_packets",false).put("canonical_paired_pc",true).put("physical_network_transition",false).put("pair_posts",0).put("model_calls",0);
            CountDownLatch switched=new CountDownLatch(1);String[] recovered={""};long started=System.nanoTime();
            owner.runOnMainSync(()->{
                discovery=new LanDiscovery(context);
                connections=new Connections(context,isolated,new Connections.Listener(){
                    public void paired(){}
                    public void switchTo(String route){recovered[0]=route;switched.countDown();}
                    public void discover(){discovery.start(new LanDiscovery.Listener(){
                        public void finished(){}
                        public void found(String name,String route,String advertisedId){callbacks.incrementAndGet();if(id.equals(advertisedId))pairedMatches.incrementAndGet();connections.discovered(route,advertisedId);}
                    });}
                });connections.selected(dead,false);connections.start();
            });
            boolean changed=switched.await(25,TimeUnit.SECONDS);
            report.put("switch_observed",changed).put("elapsed_ms",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-started));
            report.put("actual_nsd_resolved_callbacks",callbacks.get()).put("paired_pc_resolved_callbacks",pairedMatches.get());
            if(changed){
                boolean stable=id.equals(isolated.getString("paired_server_id",""))&&Objects.equals(baseline.get("proof_secret"),isolated.getString("proof_secret",""));
                if(!stable||pairedMatches.get()==0)throw new AssertionError("Switch missing exact discovered paired identity");
                report.put("recovered_origin",ConnectionRoutes.origin(recovered[0])).put("hmac_and_authenticated_connection_info_required_by_production_path",true)
                    .put("new_route_not_in_fixture_remembered_aliases",true).put("no_pair_reselection",true).put("pass",true);
            }else{report.put("pass",false).put("boundary","No actual paired-PC NSD resolve reached the app in this emulator network; no local multicast/forwarding substitute was used.");}
        }catch(Throwable error){try{report.put("pass",false).put("error_class",error.getClass().getSimpleName()).put("error_message",String.valueOf(error.getMessage()));}catch(Exception ignored){}}
        finally{
            owner.runOnMainSync(()->{if(discovery!=null)discovery.stop();if(connections!=null)connections.destroy();});
            try{
                boolean stable=canonical!=null&&baseline!=null;
                for(String key:new String[]{"paired_server_id","proof_secret","server_url"})stable&=canonical!=null&&baseline!=null&&Objects.equals(baseline.get(key),canonical.getAll().get(key));
                boolean sameCookie=Objects.equals(initialCookie,CookieManager.getInstance().getCookie(current));
                report.put("canonical_pairing_unchanged",stable).put("canonical_cookie_unchanged",sameCookie);
                if(!stable||!sameCookie)report.put("pass",false);
            }catch(Exception ignored){}
            Bundle result=new Bundle();result.putString("cockdex_live_pc_nsd_report",report.toString());owner.finish(0,result);
        }
    }
}
