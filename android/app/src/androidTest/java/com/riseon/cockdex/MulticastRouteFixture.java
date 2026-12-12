package com.riseon.cockdex;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.WebView;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.InputStreamReader;
import java.net.DatagramPacket;
import java.net.InetAddress;
import java.net.MulticastSocket;
import java.net.NetworkInterface;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Collections;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.json.JSONArray;
import org.json.JSONObject;

/** Actual UDP DNS-SD packets, production LanDiscovery and actual HTTP proof/auth. */
final class MulticastRouteFixture {
    private final Instrumentation instrumentation;
    private final JSONObject report=new JSONObject();
    private final AtomicInteger sent=new AtomicInteger(),queries=new AtomicInteger(),found=new AtomicInteger(),proofs=new AtomicInteger(),authenticated=new AtomicInteger();
    private volatile boolean running=true;
    private ServerSocket http;
    private MulticastSocket mdns;
    private Thread httpWorker,dnsWorker;
    private Connections connections;
    private LanDiscovery discovery;
    private WebView web;
    private final String id=UUID.randomUUID().toString(),secret=randomHex(),cookie=randomHex();
    private String host,origin,instance,dnsHost,canonicalCookie;
    private Map<String,?> canonicalBefore;
    private SharedPreferences canonical;
    private boolean cookieInstalled;

    MulticastRouteFixture(Instrumentation instrumentation) { this.instrumentation=instrumentation; }
    private static String randomHex() { byte[] bytes=new byte[32];new SecureRandom().nextBytes(bytes);return hex(bytes); }
    private static String hex(byte[] bytes) { StringBuilder out=new StringBuilder();for(byte b:bytes)out.append(String.format(java.util.Locale.ROOT,"%02x",b&255));return out.toString(); }
    private static byte[] unhex(String value) { byte[] out=new byte[value.length()/2];for(int n=0;n<out.length;n++)out[n]=(byte)Integer.parseInt(value.substring(n*2,n*2+2),16);return out; }
    private void check(boolean condition,String message) { if(!condition)throw new AssertionError(message); }
    private void stage(String value) { Bundle state=new Bundle();state.putString("cockdex_mdns_stage",value);instrumentation.sendStatus(1,state); }

    void run() {
        try {
            stage("begin");
            report.put("surface","owned Android test fixture: actual multicast DNS-SD packet to production LanDiscovery");
            report.put("injected_discovery_callback",false);
            report.put("canonical_pc_identity_used",false);
            report.put("synthetic_identity_in_memory_only",true);
            report.put("physical_hotspot_or_pc_lan_transition",false);
            report.put("model_calls",0);
            Context context=instrumentation.getTargetContext();
            canonical=context.getSharedPreferences("cockpit",0);canonicalBefore=canonical.getAll();
            stage("before_cookie_provider");
            instrumentation.runOnMainSync(()->CookieManager.getInstance());
            String current=canonical.getString("server_url","");
            canonicalCookie=CookieManager.getInstance().getCookie(current);
            stage("cookie_provider_ready");
            android.net.ConnectivityManager connectivity=(android.net.ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
            NetworkInterface network=null;
            for(android.net.Network candidate:connectivity.getAllNetworks()){
                android.net.NetworkCapabilities caps=connectivity.getNetworkCapabilities(candidate);android.net.LinkProperties links=connectivity.getLinkProperties(candidate);
                if(caps!=null&&links!=null&&caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI)){
                    network=NetworkInterface.getByName(links.getInterfaceName());break;
                }
            }
            check(network!=null && network.isUp() && network.supportsMulticast(),"No active Wi-Fi multicast interface for the NSD fixture");
            for(java.util.Enumeration<InetAddress> all=network.getInetAddresses();all.hasMoreElements();) {
                InetAddress value=all.nextElement();if(value instanceof java.net.Inet4Address)host=value.getHostAddress();
            }
            check(host!=null && host.startsWith("10."),"Expected dedicated emulator private IPv4");
            String syntheticCookie=CookieManager.getInstance().getCookie("http://"+host+"/");
            check(syntheticCookie==null || !syntheticCookie.contains("monitor_control="),"Synthetic fixture origin already has a pairing cookie; not overwriting");
            http=new ServerSocket(0,4,InetAddress.getByName(host));http.setSoTimeout(500);
            origin="http://"+host+":"+http.getLocalPort();
            String dead="http://"+host+":58997/";
            instance="Cockdex-QA-"+id.substring(0,8)+"._codexcockpit._tcp.local.";
            dnsHost="cockdex-qa-"+id.substring(0,8)+".local.";
            report.put("fixture_origin",origin);report.put("old_closed_origin",dead);report.put("interface",network.getName());
            mdns=new MulticastSocket(null);mdns.setReuseAddress(true);mdns.bind(new java.net.InetSocketAddress(5353));
            mdns.setNetworkInterface(network);mdns.setTimeToLive(255);mdns.setSoTimeout(300);
            mdns.joinGroup(new java.net.InetSocketAddress("224.0.0.251",5353),network);
            stage("udp_multicast_joined");
            httpWorker=new Thread(this::serve,"Cockdex-owned-mDNS-HTTP");httpWorker.start();
            dnsWorker=new Thread(this::announce,"Cockdex-owned-mDNS-UDP");dnsWorker.start();
            CountDownLatch installed=new CountDownLatch(1);
            instrumentation.runOnMainSync(()->CookieManager.getInstance().setCookie(dead,"monitor_control="+cookie+"; Path=/; HttpOnly; SameSite=Strict; Max-Age=120",ok->{cookieInstalled=Boolean.TRUE.equals(ok);CookieManager.getInstance().flush();installed.countDown();}));
            check(installed.await(4,TimeUnit.SECONDS)&&cookieInstalled,"Could not install the synthetic fixture cookie");
            stage("synthetic_cookie_installed");
            PairingRouteInstrumentation.MemoryPreferences isolated=new PairingRouteInstrumentation.MemoryPreferences(canonicalBefore);
            isolated.edit().putString("paired_server_id",id).putString("proof_secret",secret).putString("server_url",dead)
                    .putString("server_aliases",new JSONArray(Collections.singletonList(ConnectionRoutes.origin(dead))).toString()).apply();
            CountDownLatch switched=new CountDownLatch(1);String[] recovered={""};long started=System.nanoTime();
            instrumentation.runOnMainSync(()->{
                discovery=new LanDiscovery(context);
                connections=new Connections(context,isolated,new Connections.Listener(){
                    public void paired() { }
                    public void switchTo(String address) { recovered[0]=address;switched.countDown(); }
                    public void discover() { discovery.start(new LanDiscovery.Listener(){
                        public void finished() { }
                        public void found(String name,String address,String advertisedId) {
                            if(id.equals(advertisedId))found.incrementAndGet();
                            connections.discovered(address,advertisedId);
                        }
                    }); }
                });
                connections.selected(dead,false);connections.start();
            });
            boolean completed=switched.await(18,TimeUnit.SECONDS);
            stage("discovery_wait_finished");
            report.put("switch_observed",completed);
            report.put("elapsed_ms",TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-started));
            check(completed,"Real multicast discovery did not produce an authenticated route switch within 18 seconds");
            check(ConnectionRoutes.origin(recovered[0]).equals(origin),"Recovered route is not the owned discovered origin");
            check(found.get()>0 && sent.get()>0 && proofs.get()>0 && authenticated.get()>0,"Missing packet/discovery/proof/auth evidence");
            check(id.equals(isolated.getString("paired_server_id",""))&&secret.equals(isolated.getString("proof_secret","")),"Synthetic paired identity changed");
            report.put("actual_mdns_packet_discovery_proof_auto_switch",true);
            report.put("pass",true);
        } catch(Throwable error) {
            try{report.put("pass",false);report.put("error",error.getClass().getSimpleName()+": "+error.getMessage());}catch(Exception ignored){ }
        } finally {
            try {
                stage("cleanup");
                instrumentation.runOnMainSync(()->{if(connections!=null)connections.destroy();if(discovery!=null)discovery.stop();});
                if(mdns!=null && origin!=null)try{byte[] goodbye=packet(0);mdns.send(new DatagramPacket(goodbye,goodbye.length,InetAddress.getByName("224.0.0.251"),5353));}catch(Exception ignored){ }
                running=false;if(mdns!=null)mdns.close();if(http!=null)http.close();
                if(dnsWorker!=null)dnsWorker.join(1000);if(httpWorker!=null)httpWorker.join(1000);
                if(cookieInstalled) {
                    CountDownLatch removed=new CountDownLatch(1);
                    instrumentation.runOnMainSync(()->CookieManager.getInstance().setCookie(origin+"/","monitor_control=; Path=/; Max-Age=0",ok->{CookieManager.getInstance().flush();removed.countDown();}));
                    check(removed.await(3,TimeUnit.SECONDS),"Synthetic cookie cleanup did not finish");
                    String left=CookieManager.getInstance().getCookie(origin+"/");
                    check(left==null||!left.contains("monitor_control="),"Synthetic cookie remains");
                }
                if(canonical!=null) {
                    boolean identity=java.util.Objects.equals(canonicalBefore.get("paired_server_id"),canonical.getAll().get("paired_server_id"))
                            &&java.util.Objects.equals(canonicalBefore.get("proof_secret"),canonical.getAll().get("proof_secret"))
                            &&java.util.Objects.equals(canonicalBefore.get("server_url"),canonical.getAll().get("server_url"));
                    report.put("canonical_pairing_unchanged",identity);check(identity,"Canonical pairing changed");
                    boolean cookies=java.util.Objects.equals(canonicalCookie,CookieManager.getInstance().getCookie(canonical.getString("server_url","")));
                    report.put("canonical_cookie_unchanged",cookies);check(cookies,"Canonical cookie changed");
                }
                instrumentation.runOnMainSync(()->{if(web!=null)web.destroy();});
                report.put("synthetic_cookie_removed",true);report.put("owned_servers_closed",true);
            } catch(Throwable error) {try{report.put("pass",false);report.put("cleanup_error",error.getMessage());}catch(Exception ignored){ }}
            try {report.put("multicast_responses_sent",sent.get());report.put("mdns_queries_seen",queries.get());report.put("real_lan_discovery_callbacks",found.get());report.put("http_proof_requests",proofs.get());report.put("authenticated_connection_info_requests",authenticated.get());}catch(Exception ignored){ }
            Bundle result=new Bundle();result.putString("cockdex_mdns_report",report.toString());
            instrumentation.finish(report.optBoolean("pass")?Activity.RESULT_OK:Activity.RESULT_CANCELED,result);
        }
    }

    private void serve() {
        while(running)try(Socket socket=http.accept()) {
            socket.setSoTimeout(2000);BufferedReader input=new BufferedReader(new InputStreamReader(socket.getInputStream(),StandardCharsets.US_ASCII));
            String request=input.readLine();if(request==null)continue;String path=request.split(" ")[1],header;boolean authorized=false;
            while((header=input.readLine())!=null&&!header.isEmpty())if(header.toLowerCase(java.util.Locale.ROOT).startsWith("cookie:")&&header.contains("monitor_control="+cookie))authorized=true;
            JSONObject body=new JSONObject();int status=200;
            if(path.startsWith("/api/connection-proof?nonce=")) {
                String nonce=path.substring(path.indexOf('=')+1);proofs.incrementAndGet();
                Mac mac=Mac.getInstance("HmacSHA256");mac.init(new SecretKeySpec(unhex(secret),"HmacSHA256"));
                String proof=hex(mac.doFinal(("codex-cockpit-v1\n"+nonce+"\n"+id+"\n"+origin).getBytes(StandardCharsets.UTF_8)));
                body.put("server_id",id).put("origin",origin).put("proof",proof);
            } else if(path.equals("/api/control/connection-info")&&authorized) {
                authenticated.incrementAndGet();body.put("server_id",id).put("proof_secret",secret).put("name","Owned mDNS fixture")
                        .put("origins",new JSONArray(Collections.singletonList(origin)));
            } else {status=401;body.put("error","fixture only");}
            byte[] bytes=body.toString().getBytes(StandardCharsets.UTF_8);
            socket.getOutputStream().write(("HTTP/1.1 "+status+" OK\r\nContent-Type: application/json\r\nContent-Length: "+bytes.length+"\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            socket.getOutputStream().write(bytes);socket.getOutputStream().flush();
        }catch(Exception ignored){ }
    }

    private void announce() {
        long last=0;
        while(running)try {
            if(System.nanoTime()-last>TimeUnit.MILLISECONDS.toNanos(650)) {
                byte[] bytes=packet(10);mdns.send(new DatagramPacket(bytes,bytes.length,InetAddress.getByName("224.0.0.251"),5353));sent.incrementAndGet();last=System.nanoTime();
            }
            byte[] bytes=new byte[2048];DatagramPacket incoming=new DatagramPacket(bytes,bytes.length);mdns.receive(incoming);
            if(incoming.getLength()>12&&(bytes[2]&0x80)==0)queries.incrementAndGet();
        }catch(Exception ignored){ }
    }

    private static void name(DataOutputStream out,String value)throws Exception {
        for(String label:value.split("\\.")){if(label.isEmpty())continue;byte[] b=label.getBytes(StandardCharsets.UTF_8);out.writeByte(b.length);out.write(b);}out.writeByte(0);
    }
    private static byte[] encodedName(String value)throws Exception {ByteArrayOutputStream b=new ByteArrayOutputStream();name(new DataOutputStream(b),value);return b.toByteArray();}
    private static void rr(DataOutputStream out,String label,int type,int ttl,byte[] data)throws Exception {name(out,label);out.writeShort(type);out.writeShort(type==12?1:0x8001);out.writeInt(ttl);out.writeShort(data.length);out.write(data);}
    private byte[] packet(int ttl)throws Exception {
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();DataOutputStream out=new DataOutputStream(bytes);
        out.writeShort(0);out.writeShort(0x8400);out.writeShort(0);out.writeShort(4);out.writeShort(0);out.writeShort(0);
        rr(out,"_codexcockpit._tcp.local.",12,ttl,encodedName(instance));
        ByteArrayOutputStream srv=new ByteArrayOutputStream();DataOutputStream record=new DataOutputStream(srv);record.writeShort(0);record.writeShort(0);record.writeShort(http.getLocalPort());name(record,dnsHost);
        rr(out,instance,33,ttl,srv.toByteArray());
        ByteArrayOutputStream txt=new ByteArrayOutputStream();for(String value:new String[]{"id="+id,"name=Owned mDNS fixture","v=1"}){byte[] b=value.getBytes(StandardCharsets.UTF_8);txt.write(b.length);txt.write(b);}
        rr(out,instance,16,ttl,txt.toByteArray());rr(out,dnsHost,1,ttl,InetAddress.getByName(host).getAddress());return bytes.toByteArray();
    }
}
