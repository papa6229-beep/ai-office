package local.aioffice.phone;

import android.Manifest;
import android.app.*;
import android.companion.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;

public class MainActivity extends Activity {
    private TextView state, approvalResult;
    private boolean approving;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable refresh=new Runnable(){public void run(){
        String status=Store.prefs(MainActivity.this).getString("status","PC의 알림 → 휴대폰 연결에서 QR을 열어 주세요.");
        if(!Store.prefs(MainActivity.this).getString("token","").isEmpty()){
            String approval=approvalState(MainActivity.this);
            status+="\n"+("active".equals(approval)?"Android 기기 승인 확인됨 · 인증문자 공개 여부는 별도입니다.":
                "missing".equals(approval)?"Android 기기 승인 필요 · 아래 3번을 눌러 주세요.":
                "unsupported".equals(approval)?"이 휴대폰은 PC 기기 승인을 지원하지 않아요.":"Android 기기 승인 상태를 확인하지 못했어요.");
        }
        state.setText(status);handler.postDelayed(this,3000);
    }};
    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);getWindow().setStatusBarColor(0xff17191b);getWindow().setNavigationBarColor(0xff17191b);
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(1);layout.setPadding(28,48,28,28);layout.setBackgroundColor(0xff17191b);
        ScrollView scroll=new ScrollView(this);scroll.addView(layout);setContentView(scroll);
        TextView title=new TextView(this);title.setText("에이메스 연결  0.2.4");title.setTextSize(28);title.setTextColor(0xffafd94b);layout.addView(title);
        TextView info=new TextView(this);info.setText("PC는 랜선, 휴대폰은 같은 네트워크 Wi-Fi에 연결해 주세요.\n알림을 에이메스에 직접 전달해요. 답장·파일·화면 원격 제어 기능은 없어요.");info.setTextColor(0xffdddddd);info.setPadding(0,20,0,20);layout.addView(info);
        state=new TextView(this);state.setTextColor(0xffffc4d5);state.setPadding(0,8,0,20);layout.addView(state);
        button(layout,"1. PC의 QR 읽기",()->{
            if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.CAMERA},10);
            else startActivityForResult(new Intent(this,ScanActivity.class),20);
        });
        button(layout,"2. 알림 접근 허용",()->startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)));
        TextView guide=new TextView(this);
        guide.setText("휴대폰의 블루투스와 위치를 켜고 PC에서 설정 → Bluetooth 및 장치를 열어 주세요. 3번을 누른 후 내 PC 이름이 맞을 때만 승인하세요. Android가 허용하는 알림 내용이 연결한 PC에 공유됩니다.");
        guide.setTextColor(0xffdddddd);guide.setPadding(0,12,0,10);layout.addView(guide);
        button(layout,"3. 블루투스로 이 PC 확인 및 승인",this::associate);
        approvalResult=new TextView(this);
        approvalResult.setTextColor(0xffafd94b);approvalResult.setPadding(0,8,0,18);
        approvalResult.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        approvalResult.setText(saved==null?"기기 승인 결과가 여기에 표시됩니다.":saved.getString("pcApprovalResult",""));
        layout.addView(approvalResult);
        button(layout,"4. 백그라운드 연결 허용",()->{
            try{startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,Uri.parse("package:"+getPackageName())));}
            catch(Exception error){startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));}
        });
        button(layout,"연결 시작",()->{
            Store.prefs(this).edit().putBoolean("enabled",true).apply();
            if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},11);
            BridgeService.start(this);
        });
        button(layout,"휴대폰에서 연결 해제",()->new AlertDialog.Builder(this).setMessage("PC 연결을 해제할까요? 다시 연결할 때 QR이 필요해요.").setNegativeButton("취소",null).setPositiveButton("연결 해제",(d,w)->{
            Store.prefs(this).edit().putBoolean("enabled",false).remove("token").remove("events").remove("acks").apply();stopService(new Intent(this,BridgeService.class));
            if(Build.VERSION.SDK_INT>=33){int id=Store.prefs(this).getInt("association",-1);if(id>=0)try{getSystemService(CompanionDeviceManager.class).disassociate(id);}catch(Exception ignored){}}
            Store.prefs(this).edit().remove("association").apply();result("PC 연결을 해제했습니다.");Store.status(this,"연결 해제됨");
        }).show());
        TextView note=new TextView(this);note.setText("알림 접근이 막히면 앱 정보 → 오른쪽 위 메뉴 → 제한된 설정 허용을 확인해 주세요.\n\n기기 승인과 알림 접근을 허용해도 Android 정책에 따라 인증문자 등 민감한 내용은 가려질 수 있어요. 실제 수신 결과로 확인해요.\n\n휴대폰에서 지울 수 없는 알림은 오피스에서도 정리할 수 없어요. 알림 정리는 메신저 대화 읽음과 달라요.");note.setTextColor(0xffaeb2b6);note.setPadding(0,20,0,10);layout.addView(note);
    }
    private void button(LinearLayout layout,String text,Runnable action){
        Button b=new Button(this);b.setText(text);b.setAllCaps(false);b.setOnClickListener(v->action.run());layout.addView(b,new LinearLayout.LayoutParams(-1,-2));
    }
    // Never open an unrestricted picker or accept another PC's association.
    private static String pairedRadio(Context context){
        String pin=Store.prefs(context).getString("pin","");
        if(pin.isEmpty()||Store.prefs(context).getString("token","").isEmpty())return null;
        try(java.io.BufferedReader r=new java.io.BufferedReader(new java.io.InputStreamReader(
                context.getAssets().open("office-radio.txt"),java.nio.charset.StandardCharsets.US_ASCII))){
            if(!pin.equals(r.readLine()))return null;
            String mac=r.readLine();
            return mac!=null&&mac.matches("([0-9A-F]{2}:){5}[0-9A-F]{2}")?mac:null;
        }catch(java.io.IOException e){return null;}
    }
    private static boolean matchesPc(AssociationInfo item,String address){
        return address!=null&&!item.isSelfManaged()&&item.getDeviceMacAddress()!=null
                &&address.equalsIgnoreCase(item.getDeviceMacAddress().toString());
    }
    // A cached ID can survive the user revoking an association in system settings.
    static String approvalState(Context context){
        if(Build.VERSION.SDK_INT<33||!context.getPackageManager().hasSystemFeature(PackageManager.FEATURE_COMPANION_DEVICE_SETUP))return "unsupported";
        int id=Store.prefs(context).getInt("association",-1);
        String address=pairedRadio(context);
        if(id<0&&address==null)return "missing";
        try{
            for(AssociationInfo item:context.getSystemService(CompanionDeviceManager.class).getMyAssociations()){
                if(matchesPc(item,address)){
                    if(id!=item.getId())Store.prefs(context).edit().putInt("association",item.getId()).apply();
                    return "active";
                }
                if(item.getId()==id&&item.isSelfManaged())return "active";
            }
            return "missing";
        }catch(RuntimeException unavailable){return "unknown";}
    }
    @Override protected void onSaveInstanceState(Bundle out){
        out.putString("pcApprovalResult",approvalResult.getText().toString());
        super.onSaveInstanceState(out);
    }
    private void result(String message){
        approving=false;
        approvalResult.setText(message);
    }
    private void associate(){
        if(approving)return;
        if(Store.prefs(this).getString("token","").isEmpty()){result("먼저 PC의 QR을 읽어 주세요.");return;}
        if(Build.VERSION.SDK_INT<33){result("이 Android 버전에서는 기기 승인 없이 알림 접근을 사용해요.");return;}
        CompanionDeviceManager manager=getSystemService(CompanionDeviceManager.class);
        String approval=approvalState(this);
        if(!"missing".equals(approval)){
            result("active".equals(approval)?"이미 승인된 PC입니다. 추가 승인 창은 열리지 않습니다.":
                "unsupported".equals(approval)?"이 휴대폰에서는 기기 승인을 지원하지 않습니다.":"Android에서 승인 목록을 읽을 수 없습니다.");

            return;
        }
        String address=pairedRadio(this);
        if(address==null){result("연결된 PC와 설치 파일의 기기 정보가 일치하지 않습니다. 이 PC용 업데이트 파일을 확인해 주세요.");return;}
        android.location.LocationManager location=getSystemService(android.location.LocationManager.class);
        if(location!=null&&!location.isLocationEnabled()){
            result("주변 기기를 찾으려면 휴대폰의 위치 기능을 켜고 3번을 눌러 주세요.");return;
        }
        try {
            approving=true;approvalResult.setText("연결한 PC를 찾고 있습니다. Android가 표시하는 PC 이름을 확인해 주세요.");
            handler.postDelayed(()->{if(approving&&hasWindowFocus())result("PC를 찾지 못했습니다. PC의 Bluetooth 설정 화면을 열고 휴대폰의 Bluetooth와 위치를 확인해 주세요.");},45000);
            BluetoothDeviceFilter filter=new BluetoothDeviceFilter.Builder().setAddress(address).build();
            AssociationRequest request=new AssociationRequest.Builder().addDeviceFilter(filter).setSingleDevice(true).build();
            manager.associate(request,getMainExecutor(),new CompanionDeviceManager.Callback(){
                @Override public void onAssociationPending(IntentSender sender){
                    if(!approving||isFinishing()||isDestroyed()||!address.equals(pairedRadio(MainActivity.this)))return;
                    try{startIntentSenderForResult(sender,30,null,0,0,0);}
                    catch(Exception error){result("기기 승인 화면을 열지 못했습니다. "+error.getClass().getSimpleName());}
                }
                @Override public void onAssociationCreated(AssociationInfo info){
                    if(!matchesPc(info,pairedRadio(MainActivity.this))){result("선택한 기기가 연결된 PC와 일치하지 않습니다.");return;}
                    Store.prefs(MainActivity.this).edit().putInt("association",info.getId()).apply();
                    result("Android에서 이 PC의 기기 승인을 확인했습니다.");
                    if(Store.prefs(MainActivity.this).getBoolean("enabled",false))BridgeService.start(MainActivity.this);
                }
                @Override public void onFailure(CharSequence error){result("기기 승인이 완료되지 않았습니다. 휴대폰의 Bluetooth와 위치, PC의 Bluetooth 설정 화면을 확인해 주세요.");}
            });
        }catch(Exception error){result("Android에서 승인 요청을 시작하지 못했습니다. "+error.getClass().getSimpleName()+" · Android API "+Build.VERSION.SDK_INT);}
    }
    @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(request,permissions,grants);
        if(request==10&&grants.length>0&&grants[0]==PackageManager.PERMISSION_GRANTED)startActivityForResult(new Intent(this,ScanActivity.class),20);
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==30){
            if("active".equals(approvalState(this)))result("Android 기기 승인을 확인했습니다.");
            else if(result!=RESULT_OK)result("기기 승인 미완료 ("+result+"). PC의 Bluetooth 설정 화면과 휴대폰의 Bluetooth 및 위치를 확인해 주세요.");
            else result("승인 결과를 확인 중입니다. 상단의 기기 승인 상태를 확인해 주세요.");
            return;
        }
        if(request==20&&result==RESULT_OK&&data!=null){
            String value=data.getStringExtra("qr");Store.status(this,"PC 연결을 확인하고 있어요.");
            new Thread(()->{
                try{Transport.pair(this,value);BridgeService.start(this);}
                catch(Exception error){Store.status(this,"QR 연결 실패 · PC와 같은 네트워크인지 확인하고 QR을 새로 읽어 주세요.");}
            },"pair-pc").start();
        }
    }
    @Override protected void onResume(){super.onResume();handler.post(refresh);}
    @Override protected void onPause(){handler.removeCallbacks(refresh);super.onPause();}
}
