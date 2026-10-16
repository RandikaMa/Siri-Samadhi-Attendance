import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import Logo from "@/assets/bg.png";
import { useState } from "react";

function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, SetError] = useState("");

  const handleLogin = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();

    SetError("");

    if(!email || !password){
      SetError("Please enter email & password");
      return;
    }
  };
  return (
    <>
      <div
        className="bg-[url(/img/mountains.jpg)] bg-cover bg-center"
        style={{ backgroundImage: `url(${Logo})` }}
      >
        <div className="grid min-h-screen place-items-center drop-shadow-lg">
          <Card className="w-full max-w-sm rounded-xl shadow-xl/30 border-4 border-indigo-500/50">
            <form
              id="form-submit"
              onSubmit={handleLogin}
              className="login-form"
            >
              <CardHeader>
                <CardTitle className="text-2xl font-bold text-green-900 uppercase pb-8 pt-4">
                  Login to your account
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex flex-col gap-6 pl-4 pr-4">
                  <div className="grid gap-2">
                    <Label htmlFor="email">Email</Label>
                    <Input
                      id="email"
                      type="email"
                      placeholder="m@example.com"
                      className="h-12 rounded-md border-y-indigo-500 bg-amber-200"
                      
                    />
                  </div>
                  <div className="grid gap-2">
                    <div className="flex items-center">
                      <Label htmlFor="password">Password</Label>
                    </div>
                    <Input
                      id="password"
                      type="password"
                      className="h-12 rounded-md border-y-indigo-500 bg-amber-200"
                      
                    />
                  </div>
                </div>
              </CardContent>
              <CardFooter className="flex-col gap-2 pb-8 pt-8">
                <Button type="submit" className="w-80 h-12 rounded-full">
                  Login
                </Button>
              </CardFooter>
            </form>
          </Card>
        </div>
      </div>
    </>
  );
}
export default Login;
