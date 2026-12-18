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
        TextView title=new TextView(this);title.setText("에이메스 연결");title.setTextSize(28);title.setTextColor(0xffafd94b);layout.addView(title);
        TextView info=new TextView(this);info.setText("PC는 랜선, 휴대폰은 같은 네트워크 Wi-Fi에 연결해 주세요.\n알림을 에이메스에 직접 전달해요. 답장·파일·화면 원격 제어 기능은 없어요.");info.setTextColor(0xffdddddd);info.setPadding(0,20,0,20);layout.addView(info);
        state=new TextView(this);state.setTextColor(0xffffc4d5);state.setPadding(0,8,0,20);layout.addView(state);
        button(layout,"1. PC의 QR 읽기",()->{
            if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.CAMERA},10);
            else startActivityForResult(new Intent(this,ScanActivity.class),20);
        });
        button(layout,"2. 알림 접근 허용",()->startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)));
        button(layout,"3. 연결한 PC를 기기로 승인",this::associate);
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
    // A cached ID can survive the user revoking an association in system settings.
    static String approvalState(Context context){
        if(Build.VERSION.SDK_INT<33||!context.getPackageManager().hasSystemFeature(PackageManager.FEATURE_COMPANION_DEVICE_SETUP))return "unsupported";
        int id=Store.prefs(context).getInt("association",-1);
        if(id<0)return "missing";
        try{
            for(AssociationInfo item:context.getSystemService(CompanionDeviceManager.class).getMyAssociations()){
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
        try {
            approving=true;approvalResult.setText("Android 기기 승인 창을 요청했습니다.");
            handler.postDelayed(()->{if(approving&&hasWindowFocus())result("Android 승인 응답이 없습니다. 기기 설정에서 연결 상태를 확인해 주세요.");},15000);
            AssociationRequest request=new AssociationRequest.Builder().setSelfManaged(true).setDisplayName("AI OFFICE PC").build();
            manager.associate(request,getMainExecutor(),new CompanionDeviceManager.Callback(){
                @Override public void onAssociationPending(IntentSender sender){try{startIntentSenderForResult(sender,30,null,0,0,0);}catch(Exception error){result("Android 기기 승인 화면을 열지 못했어요.");}}
                @Override public void onAssociationCreated(AssociationInfo info){Store.prefs(MainActivity.this).edit().putInt("association",info.getId()).apply();result("연결한 PC의 기기 승인을 받았어요.");BridgeService.start(MainActivity.this);}
                @Override public void onFailure(CharSequence error){result("기기 승인이 취소됐거나 Android에서 승인하지 않았어요.");}
            });
        }catch(Exception error){result("Android에 기기 승인을 요청하지 못했어요.");}
    }
    @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(request,permissions,grants);
        if(request==10&&grants.length>0&&grants[0]==PackageManager.PERMISSION_GRANTED)startActivityForResult(new Intent(this,ScanActivity.class),20);
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==30){
            if(result!=RESULT_OK)result("기기 승인 절차가 완료되지 않았습니다.");
            else if("active".equals(approvalState(this)))result("Android 기기 승인을 확인했습니다.");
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
